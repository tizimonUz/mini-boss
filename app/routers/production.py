"""Ishlab chiqarish — hodim orqali: Bo'limlar → bo'lim hodimlari → hodimga ish berish / bajarildi.

Har bir bo'limda hodim bo'yicha jadval: Berildi (hodimda, hali boshlamagan) / Jarayonda / Bajarildi (bugun).
Ish yo'li: Ish berish (give) → Jarayonga o'tkazish (start) → Bajarildi (done, keyingi bo'lim tanlanadi).
- Bichuvchiga: mato + kg + model beriladi (POST /batches, worker_id bilan) — partiya ochiladi. Bichib bo'lgach
  POST /batches/{id}/stage-works (bichuv, next_stage).
- Boshqa bo'limlarda: modelning o'zi tanlanadi. Berilgan son shu filialdagi shu modelning ochiq ishlariga (eng
  eskisidan) taqsimlanadi; "Bajarildi" avval hodimning o'zidagi jarayondagi ishdan, keyin kutayotgandan olinadi.
"""
from datetime import date

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_db
from app.deps import access, not_future
from app.errors import conflict, validation
from app.models import (
    STAGE_NAMES,
    STAGES,
    Batch,
    Model,
    StageDefect,
    StageTake,
    StageWork,
    Worker,
)
from app.perms import Access
from app.routers.batches import (
    BatchDetail,
    _check_next,
    _check_worker,
    _stage_price,
    batch_detail,
)
from app.schemas import In, KgOut, Out, Qty, StageCode
from app.services import stock
from app.services.production import (
    Chain,
    enabled_stages,
    lock_batch,
    refresh_batch,
    ensure_takes,
    routed_map,
    started_map,
    worker_maps,
)

router = APIRouter(tags=["Ishlab chiqarish: hodim orqali"])


# ---------- sxemalar ----------
class StageSummary(Out):
    stage: StageCode
    name: str
    workers: int = Field(description="Shu bo'limdagi faol hodimlar")
    waiting: int = Field(description="Kutmoqda: bo'limga kelgan, hali hech kimga berilmagan")
    given: int = Field(0, description="Hodimlarga berilgan, hali jarayonga o'tkazilmagan")
    in_process: int = Field(description="Jarayonda: hodimlar ishlayapti")
    done_today: int = Field(description="Bugun bajarilgan")


class ModelQty(Out):
    model_id: int
    model_name: str
    color: str | None = None
    qty: int


class CutJob(Out):
    batch_id: int
    code: str
    model_id: int | None
    model_name: str | None
    color: str | None = None
    kg: KgOut
    cut_qty: int = Field(description="Shu ishdan hozircha bichilgan dona")
    started: bool = Field(False, description="Jarayonga o'tkazilganmi")


class WorkerRow(Out):
    worker_id: int
    full_name: str
    filial_id: int
    given: int = Field(description="Hodimda, hali jarayonga o'tkazilmagan (bichuvda — boshlanmagan ishlar soni)")
    given_kg: KgOut | None = Field(None, description="Bichuvda: bugun berilgan mato, kg")
    in_process: int = Field(description="Hozir jarayonda (bichuvda — boshlangan, bichilmagan ishlar soni)")
    done: int = Field(description="Bugun bajarildi, dona")
    given_by_model: list[ModelQty] = []
    in_process_by_model: list[ModelQty] = []
    cut_jobs: list[CutJob] = Field(default_factory=list, description="Bichuvda: hodimdagi ochiq ishlar")


class GiveIn(In):
    stage: StageCode
    worker_id: int
    model_id: int
    qty: Qty
    date: date


class StartIn(In):
    stage: StageCode
    worker_id: int
    model_id: int | None = Field(None, description="Bichuvdan boshqa bo'limlarda")
    qty: Qty | None = Field(None, description="Bichuvdan boshqa bo'limlarda")
    batch_id: int | None = Field(None, description="Bichuvda: qaysi ish")
    date: date


class DoneIn(In):
    stage: StageCode
    worker_id: int
    model_id: int
    qty: Qty
    date: date
    next_stage: StageCode | None = Field(None, description="Upakovkada berilmaydi (omborga tushadi)")


class ResultOut(Out):
    batches: list[BatchDetail]


# ---------- yordamchilar ----------
def _open_batches(db: Session, filial_id: int | None, model_id: int | None = None) -> list[Batch]:
    stmt = select(Batch).where(Batch.deleted_at.is_(None), Batch.status == "open", Batch.model_id.is_not(None))
    if filial_id is not None:
        stmt = stmt.where(Batch.filial_id == filial_id)
    if model_id is not None:
        stmt = stmt.where(Batch.model_id == model_id)
    return list(db.scalars(stmt.order_by(Batch.id)))


def _chains(db: Session, batches: list[Batch]) -> dict[int, Chain]:
    """Ko'p partiya uchun zanjirlar — guruhlangan so'rovlar bilan."""
    ids = [b.id for b in batches]
    if not ids:
        return {}
    done: dict[int, dict[str, int]] = {}
    brak: dict[int, dict[str, int]] = {}
    for bid, st, q in db.execute(select(StageWork.batch_id, StageWork.stage, func.sum(StageWork.qty))
                                 .where(StageWork.batch_id.in_(ids), StageWork.deleted_at.is_(None))
                                 .group_by(StageWork.batch_id, StageWork.stage)):
        done.setdefault(bid, {})[st] = int(q)
    for bid, st, q in db.execute(select(StageDefect.batch_id, StageDefect.stage, func.sum(StageDefect.qty))
                                 .where(StageDefect.batch_id.in_(ids), StageDefect.deleted_at.is_(None))
                                 .group_by(StageDefect.batch_id, StageDefect.stage)):
        brak.setdefault(bid, {})[st] = int(q)
    routes = routed_map(db, ids)
    taken, done_by = worker_maps(db, ids)
    started = started_map(db, ids)
    mids = {b.model_id for b in batches if b.model_id}
    models = {m.id: m for m in db.scalars(select(Model).where(Model.id.in_(mids)))} if mids else {}
    return {b.id: Chain(enabled=enabled_stages(models.get(b.model_id)), done=done.get(b.id, {}),
                        brak=brak.get(b.id, {}), routed=routes.get(b.id, {}), taken=taken.get(b.id, {}),
                        done_by=done_by.get(b.id, {}), started=started.get(b.id, {})) for b in batches}


def _model_names(db: Session, ids: set[int]) -> dict[int, tuple[str, str | None]]:
    if not ids:
        return {}
    return {i: (n, c) for i, n, c in db.execute(select(Model.id, Model.name, Model.color).where(Model.id.in_(ids)))}


def _worker(db: Session, acc: Access, worker_id: int, stage: str) -> Worker:
    w = db.get(Worker, worker_id)
    if w is None:
        raise validation(f"Hodim topilmadi (id={worker_id})", {"field": "worker_id"})
    acc.check_write(w.filial_id)
    _check_worker(db, w.id, w.filial_id)
    if w.position != stage:
        raise validation(f"{w.full_name} {STAGE_NAMES[stage]} bo'limida ishlamaydi", {"field": "worker_id"})
    return w


def _lock_all(db: Session, batches: list[Batch]) -> list[Batch]:
    return [lock_batch(db, b.id) for b in batches]


# ---------- ko'rish ----------
@router.get("/production/stages", response_model=list[StageSummary], summary="Bo'limlar: kutmoqda, jarayonda, bugun")
def stages(filial_id: int | None = None, day: date | None = Query(None, alias="date"),
           acc: Access = Depends(access("batches")), db: Session = Depends(get_db)):
    filial_id = acc.read_filial(filial_id)
    day = day or date.today()
    batches = _open_batches(db, filial_id)
    chains = _chains(db, batches)
    wait = {s: 0 for s in STAGES}
    given = {s: 0 for s in STAGES}
    inproc = {s: 0 for s in STAGES}
    for b in batches:
        c = chains[b.id]
        for s in c.stages():
            if s == "bichuv":
                continue
            wait[s] += max(c.waiting(s), 0)
            given[s] += sum(c.given_by(s).values())
            inproc[s] += sum(c.working_by(s).values())
        if not c.cut:
            if b.started_on is None:
                given["bichuv"] += 1
            else:
                inproc["bichuv"] += 1
    wq = select(Worker.position, func.count()).where(Worker.is_active.is_(True))
    dq = (select(StageWork.stage, func.sum(StageWork.qty)).join(Batch, Batch.id == StageWork.batch_id)
          .where(StageWork.deleted_at.is_(None), Batch.deleted_at.is_(None), StageWork.date == day))
    if filial_id is not None:
        wq = wq.where(Worker.filial_id == filial_id)
        dq = dq.where(Batch.filial_id == filial_id)
    workers = dict(db.execute(wq.group_by(Worker.position)).all())
    done = {s: int(q) for s, q in db.execute(dq.group_by(StageWork.stage))}
    return [StageSummary(stage=s, name=STAGE_NAMES[s], workers=workers.get(s, 0), waiting=wait[s],
                         given=given[s], in_process=inproc[s], done_today=done.get(s, 0)) for s in STAGES]


@router.get("/production/stages/{stage}/waiting", response_model=list[ModelQty],
            summary="Bo'limda kutayotgan ish — model bo'yicha (hodimga berish uchun)")
def waiting_models(stage: StageCode, filial_id: int | None = None, acc: Access = Depends(access("batches")),
                   db: Session = Depends(get_db)):
    filial_id = acc.read_filial(filial_id)
    batches = _open_batches(db, filial_id)
    chains = _chains(db, batches)
    by: dict[int, int] = {}
    for b in batches:
        c = chains[b.id]
        if stage in c.stages() and stage != "bichuv":
            w = c.waiting(stage)
            if w > 0:
                by[b.model_id] = by.get(b.model_id, 0) + w
    names = _model_names(db, set(by))
    return sorted((ModelQty(model_id=m, model_name=names[m][0], color=names[m][1], qty=q) for m, q in by.items()),
                  key=lambda r: r.model_name)


@router.get("/production/stages/{stage}/workers", response_model=list[WorkerRow],
            summary="Bo'lim hodimlari: bugun berildi / jarayonda / bajarildi")
def stage_workers(stage: StageCode, filial_id: int | None = None, day: date | None = Query(None, alias="date"),
                  acc: Access = Depends(access("batches")), db: Session = Depends(get_db)):
    filial_id = acc.read_filial(filial_id)
    day = day or date.today()
    wq = select(Worker).where(Worker.position == stage, Worker.is_active.is_(True))
    if filial_id is not None:
        wq = wq.where(Worker.filial_id == filial_id)
    workers = list(db.scalars(wq.order_by(Worker.full_name)))
    if not workers:
        return []
    wids = [w.id for w in workers]
    done = dict(db.execute(select(StageWork.worker_id, func.sum(StageWork.qty))
                           .where(StageWork.worker_id.in_(wids), StageWork.stage == stage, StageWork.date == day,
                                  StageWork.deleted_at.is_(None)).group_by(StageWork.worker_id)).all())
    rows: dict[int, WorkerRow] = {w.id: WorkerRow(worker_id=w.id, full_name=w.full_name, filial_id=w.filial_id,
                                                  given=0, in_process=0, done=int(done.get(w.id, 0)))
                                  for w in workers}
    if stage == "bichuv":
        from app.models import BatchMaterial
        given = db.execute(select(Batch.worker_id, func.count(func.distinct(Batch.id)), func.sum(BatchMaterial.kg))
                           .join(BatchMaterial, BatchMaterial.batch_id == Batch.id)
                           .where(Batch.worker_id.in_(wids), Batch.deleted_at.is_(None),
                                  func.date(Batch.created_at) == day).group_by(Batch.worker_id)).all()
        for wid, n, kg in given:
            rows[wid].given_kg = kg
        jobs = list(db.scalars(select(Batch).where(Batch.worker_id.in_(wids), Batch.deleted_at.is_(None),
                                                   Batch.status == "open").order_by(Batch.id)))
        names = _model_names(db, {b.model_id for b in jobs if b.model_id})
        chains = _chains(db, jobs)
        for b in jobs:
            cut = chains[b.id].cut
            if cut and any(chains[b.id].done.get(s, 0) for s in STAGES[1:]):
                continue  # bichib bo'lingan va keyingi bo'limlarga o'tgan — bichuvchida emas
            n, c = names.get(b.model_id, (None, None)) if b.model_id else (None, None)
            rows[b.worker_id].cut_jobs.append(CutJob(batch_id=b.id, code=b.code, model_id=b.model_id, model_name=n,
                                                     color=c, kg=sum((m.kg for m in b.materials), 0), cut_qty=cut,
                                                     started=b.started_on is not None or cut > 0))
            if not cut:
                if b.started_on is None:
                    rows[b.worker_id].given += 1
                else:
                    rows[b.worker_id].in_process += 1
        return list(rows.values())
    batches = _open_batches(db, filial_id)
    chains = _chains(db, batches)
    gper: dict[int, dict[int, int]] = {}
    wper: dict[int, dict[int, int]] = {}
    for b in batches:
        c = chains[b.id]
        for per, src in ((gper, c.given_by(stage)), (wper, c.working_by(stage))):
            for wid, q in src.items():
                if wid in rows:
                    d = per.setdefault(wid, {})
                    d[b.model_id] = d.get(b.model_id, 0) + q
    names = _model_names(db, {m for per in (gper, wper) for d in per.values() for m in d})

    def models(d: dict[int, int]) -> list[ModelQty]:
        return [ModelQty(model_id=m, model_name=names[m][0], color=names[m][1], qty=q) for m, q in d.items()]

    for wid, d in gper.items():
        rows[wid].given = sum(d.values())
        rows[wid].given_by_model = models(d)
    for wid, d in wper.items():
        rows[wid].in_process = sum(d.values())
        rows[wid].in_process_by_model = models(d)
    return list(rows.values())


# ---------- amallar ----------
@router.post("/production/give", response_model=ResultOut, status_code=201,
             summary="Hodimga ish berish (model + dona) — «Berildi»",
             description="Shu filialdagi shu modelning ochiq ishlaridan (eng eskisidan) kutayotgan ish beriladi. "
                         "Yetmasa — 409 STAGE_QTY_EXCEEDED. Bichuvda emas (bichuvchiga POST /batches worker_id bilan).")
def give(data: GiveIn, acc: Access = Depends(access("batches")), db: Session = Depends(get_db)):
    if data.stage == "bichuv":
        raise validation("Bichuvchiga mato beriladi: yangi ish oching", {"field": "stage"})
    not_future(data.date)
    w = _worker(db, acc, data.worker_id, data.stage)
    batches = _lock_all(db, _open_batches(db, w.filial_id, data.model_id))
    chains = _chains(db, batches)
    avail = sum(max(chains[b.id].waiting(data.stage), 0) for b in batches if data.stage in chains[b.id].stages())
    if data.qty > avail:
        raise conflict("STAGE_QTY_EXCEEDED", f"{STAGE_NAMES[data.stage]}da bu modeldan {avail} ta kutmoqda, "
                       f"{data.qty} ta berildi", {"stage": data.stage, "available": avail, "requested": data.qty})
    left, touched = data.qty, []
    for b in batches:
        c = chains[b.id]
        if data.stage not in c.stages():
            continue
        q = min(left, max(c.waiting(data.stage), 0))
        if q <= 0:
            continue
        t = StageTake(batch_id=b.id, stage=data.stage, worker_id=w.id, qty=q, date=data.date, created_by=acc.user.id)
        db.add(t)
        db.flush()
        audit.log(db, acc.user, "create", "stage_take", t.id,
                  f"Ish berildi: {STAGE_NAMES[t.stage]} — {w.full_name}, {q} dona ({b.code})",
                  after=audit.snap(t), filial_id=b.filial_id)
        touched.append(b)
        left -= q
        if left == 0:
            break
    db.commit()
    return ResultOut(batches=[batch_detail(db, b, show_cost=acc.user.role == "boss") for b in touched])


@router.post("/production/start", response_model=ResultOut, status_code=201,
             summary="Hodimga berilgan ishni jarayonga o'tkazish",
             description="Bichuvda: batch_id (ish). Boshqa bo'limlarda: model_id + qty — hodimga berilgan, hali "
                         "boshlanmagan ishdan (eng eski ishdan) olinadi. Yetmasa — 409 STAGE_QTY_EXCEEDED.")
def start(data: StartIn, acc: Access = Depends(access("batches")), db: Session = Depends(get_db)):
    not_future(data.date)
    w = _worker(db, acc, data.worker_id, data.stage)
    if data.stage == "bichuv":
        if data.batch_id is None:
            raise validation("Qaysi ish ekanini tanlang", {"field": "batch_id"})
        b = lock_batch(db, data.batch_id)
        if b.worker_id != w.id:
            raise validation(f"Bu ish {w.full_name}ga berilmagan", {"field": "batch_id"})
        if b.started_on is None:
            b.started_on = data.date
            audit.log(db, acc.user, "update", "batch", b.id, f"Bichuv jarayonga: {w.full_name} ({b.code})",
                      filial_id=b.filial_id)
        db.commit()
        return ResultOut(batches=[batch_detail(db, b, show_cost=acc.user.role == "boss")])
    if data.model_id is None or data.qty is None:
        raise validation("Model va sonni kiriting", {"field": "model_id" if data.model_id is None else "qty"})
    batches = _lock_all(db, _open_batches(db, w.filial_id, data.model_id))
    chains = _chains(db, batches)
    pend = {b.id: chains[b.id].given_by(data.stage).get(w.id, 0) for b in batches}
    avail = sum(pend.values())
    if data.qty > avail:
        raise conflict("STAGE_QTY_EXCEEDED", f"{w.full_name}da bu modeldan {avail} ta berilgan (boshlanmagan), "
                       f"{data.qty} ta kiritildi", {"stage": data.stage, "available": avail, "requested": data.qty})
    left, touched = data.qty, []
    for b in batches:
        q = min(left, pend[b.id])
        if q <= 0:
            continue
        c = chains[b.id]
        # boshlangan soni bajarilgandan kam bo'lsa (eski yozuvlar) — avval tenglashtiriladi
        s = c.started.get(data.stage, {}).get(w.id, 0)
        d = c.done_by.get(data.stage, {}).get(w.id, 0)
        t = StageTake(batch_id=b.id, stage=data.stage, worker_id=w.id, qty=q + max(d - s, 0), date=data.date,
                      kind="start", created_by=acc.user.id)
        db.add(t)
        db.flush()
        audit.log(db, acc.user, "create", "stage_take", t.id,
                  f"Jarayonga: {STAGE_NAMES[t.stage]} — {w.full_name}, {q} dona ({b.code})",
                  after=audit.snap(t), filial_id=b.filial_id)
        touched.append(b)
        left -= q
        if left == 0:
            break
    db.commit()
    return ResultOut(batches=[batch_detail(db, b, show_cost=acc.user.role == "boss") for b in touched])


@router.post("/production/done", response_model=ResultOut, status_code=201,
             summary="Hodim bajardi (model + dona + keyingi bo'lim)",
             description="Avval hodimdagi jarayondagi ishdan, keyin bo'limda kutayotgandan olinadi (eng eski ishdan). "
                         "Upakovka — omborga tushadi. Bichuvda emas (POST /batches/{id}/stage-works).")
def done(data: DoneIn, acc: Access = Depends(access("batches")), db: Session = Depends(get_db)):
    if data.stage == "bichuv":
        raise validation("Bichuvda qaysi ish bichilganini tanlang", {"field": "stage"})
    not_future(data.date)
    w = _worker(db, acc, data.worker_id, data.stage)
    batches = _lock_all(db, _open_batches(db, w.filial_id, data.model_id))
    chains = _chains(db, batches)
    live = [b for b in batches if data.stage in chains[b.id].stages()]
    mine = {b.id: chains[b.id].in_process_by(data.stage).get(w.id, 0) for b in live}
    free = {b.id: max(chains[b.id].waiting(data.stage), 0) for b in live}
    avail = sum(mine.values()) + sum(free.values())
    if data.qty > avail:
        raise conflict("STAGE_QTY_EXCEEDED", f"{STAGE_NAMES[data.stage]}da bu modeldan {w.full_name}da "
                       f"{sum(mine.values())} ta jarayonda va {sum(free.values())} ta kutmoqda, {data.qty} ta kiritildi",
                       {"stage": data.stage, "available": avail, "requested": data.qty})
    plan: dict[int, int] = {}
    left = data.qty
    for pool in (mine, free):
        for b in live:
            q = min(left, pool[b.id])
            if q > 0:
                plan[b.id] = plan.get(b.id, 0) + q
                left -= q
        if left == 0:
            break
    model = db.get(Model, data.model_id)
    rate = _stage_price(model, data.stage)
    touched = []
    for b in live:
        q = plan.get(b.id, 0)
        if not q:
            continue
        c = chains[b.id]
        nxt = _check_next(c, data.stage, data.next_stage)
        ensure_takes(db, acc.user, c, b, data.stage, w.id, q, data.date)
        sw = StageWork(batch_id=b.id, stage=data.stage, next_stage=nxt, worker_id=w.id, qty=q, rate_uzs=rate,
                       amount_uzs=rate * q, date=data.date, created_by=acc.user.id)
        db.add(sw)
        db.flush()
        if data.stage == "upakovka":
            stock.move(db, acc.user, "filial", b.filial_id, model.id, q, "production", sw.id, sw.date)
        c.add(data.stage, q, nxt, w.id)
        c.check()
        refresh_batch(b, c)
        to = f" → {STAGE_NAMES[nxt]}" if nxt else " → omborga"
        audit.log(db, acc.user, "create", "stage_work", sw.id,
                  f"{STAGE_NAMES[sw.stage]}: {w.full_name} — {q} dona{to} ({b.code})",
                  after=audit.snap(sw), filial_id=b.filial_id)
        touched.append(b)
    db.commit()
    return ResultOut(batches=[batch_detail(db, b, show_cost=acc.user.role == "boss") for b in touched])
