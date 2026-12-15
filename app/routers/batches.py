"""Partiya, bosqich yozuvlari va brak."""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.config import now
from app.db import get_db
from app.deps import Page, Period, access, not_future
from app.errors import conflict, forbidden, insufficient, not_found, validation
from app.models import (
    STAGE_NAMES,
    Batch,
    BatchMaterial,
    Filial,
    Model,
    RawMaterial,
    StageDefect,
    StageTake,
    StageWork,
    Worker,
)
from app.perms import Access, check_owner
from app.routers.models_ import stage_rate
from app.schemas import (
    Day,
    In,
    Kg,
    KgOut,
    Note,
    Out,
    PageOut,
    Qty,
    Som,
    StageCode,
    TkDateTime,
)
from app.services import stock
from app.services.costing import BatchCost, batch_costs
from app.services.production import (
    Chain,
    enabled_stages,
    load_chain,
    lock_batch,
    refresh_batch,
    routed_map,
    ensure_takes,
    release_takes,
    worker_maps,
)

router = APIRouter(tags=["Ishlab chiqarish: partiya, bosqichlar, brak"])


# ---------- sxemalar ----------
class MaterialIn(In):
    raw_material_id: int
    kg: Kg


class BatchIn(In):
    filial_id: int
    model_id: int | None = Field(None, description="Ixtiyoriy; bichuvdagi birinchi yozuvda majburiy")
    worker_id: int | None = Field(None, description="Mato berilgan bichuvchi (hodim orqali ish berish)")
    materials: list[MaterialIn] = Field(min_length=1, max_length=50)
    note: Note | None = None
    model_config = {"json_schema_extra": {"examples": [{
        "filial_id": 1, "materials": [{"raw_material_id": 5, "kg": "30.000"}, {"raw_material_id": 6, "kg": "12.5"}],
        "note": "Qora futbolkalar"}]}}


class BatchPatch(In):
    model_id: int | None = None
    note: Note | None = None


class EntryIn(In):
    worker_id: int
    qty: Qty


class StageWorksIn(In):
    stage: StageCode
    date: date
    next_stage: StageCode | None = Field(
        None, description="Qaysi bo'limga topshirildi. Berilmasa — modeldagi tartib bo'yicha keyingisi. "
                          "Upakovkada berilmaydi (omborga tushadi).")
    model_id: int | None = Field(None, description="Bichuvdagi birinchi yozuvda majburiy")
    entries: list[EntryIn] = Field(min_length=1, max_length=100)
    model_config = {"json_schema_extra": {"examples": [{
        "stage": "tikuv", "date": "2026-12-14",
        "entries": [{"worker_id": 7, "qty": 50}, {"worker_id": 9, "qty": 30}]}]}}


class StageWorkPatch(In):
    worker_id: int | None = None
    qty: Qty | None = None
    date: Day | None = None
    next_stage: StageCode | None = None


class DefectIn(In):
    stage: StageCode
    qty: Qty
    note: Note = Field(min_length=1, description="Brak izohi majburiy")
    date: date
    model_config = {"json_schema_extra": {"examples": [{
        "stage": "tikuv", "qty": 2, "note": "Chok qiyshiq", "date": "2026-12-14"}]}}


class MaterialOut(Out):
    raw_material_id: int
    name: str
    color: str | None
    kg: KgOut


class WorkerQty(Out):
    worker_id: int
    worker_name: str | None = None
    qty: int


class StageState(Out):
    stage: StageCode
    name: str
    received: int | None = Field(None, description="Berildi: shu bo'limga topshirilgan jami (bichuv uchun null)")
    in_process: int = Field(0, description="Jarayonda: hodimlar olgan, hali bajarilmagan")
    in_process_by: list[WorkerQty] = Field(default_factory=list, description="Jarayonda — qaysi hodimda nechta")
    done: int
    brak: int
    waiting: int | None = Field(description="Bichuv uchun null")


class WorkOut(Out):
    id: int
    batch_id: int
    stage: StageCode
    worker_id: int
    worker_name: str | None = None
    qty: int
    next_stage: StageCode | None = Field(None, description="Topshirilgan bo'lim (upakovkada null — omborga)")
    rate_uzs: int
    amount_uzs: int
    date: date
    created_by: int | None
    created_at: TkDateTime


class DefectOut(Out):
    id: int
    batch_id: int
    stage: StageCode
    qty: int
    note: str | None
    date: date
    created_by: int | None
    created_at: TkDateTime


class BatchOut(Out):
    id: int
    code: str
    filial_id: int
    model_id: int | None
    model_name: str | None = None
    cut_qty: int | None
    status: str
    worker_id: int | None = None
    worker_name: str | None = None
    note: str | None
    total_kg: KgOut = Decimal("0")
    materials: list[MaterialOut] = []
    created_by: int | None
    created_at: TkDateTime
    progress: list["StageProgress"] | None = Field(
        None, description="Ro'yxatda: har bir yoqilgan bosqich — bajarilgan, brak, kutayotgan (8 katakli progress)")


class StageProgress(Out):
    stage: StageCode
    done: int
    brak: int
    in_process: int = 0
    waiting: int | None = Field(description="Bichuv uchun null")


BatchOut.model_rebuild()


class StageCostOut(Out):
    stage: StageCode
    name: str
    qty: int
    amount_uzs: int
    unit_uzs: int = Field(description="1 dona uchun o'rtacha haq")


class CostOut(Out):
    """Tannarx — faqat boshliqqa ko'rinadi."""
    material_uzs: int = Field(description="Partiyaga ketgan mato puli")
    cut_qty: int
    material_unit_uzs: int = Field(description="1 donaga mato ulushi")
    stages: list[StageCostOut]
    wages_unit_uzs: int = Field(description="1 donaga barcha bo'limlar haqi")
    production_unit_uzs: int = Field(description="Matodan tayyor mahsulotgacha 1 dona")
    overhead_unit_uzs: int = Field(description="Boshliq qo'shgan xarajat (svet, suv...) 1 dona uchun")
    unit_cost_uzs: int = Field(description="Tannarx 1 dona = ishlab chiqarish + qo'shimcha xarajat")
    produced_qty: int
    sold_qty: int
    available_qty: int


class TakeOut(Out):
    id: int
    batch_id: int
    kind: str = Field("give", description="give — hodimga berildi, start — jarayonga o'tkazildi")
    stage: StageCode
    worker_id: int
    worker_name: str | None = None
    qty: int
    date: date
    created_by: int | None
    created_at: TkDateTime


class TakesIn(In):
    stage: StageCode
    date: date
    entries: list[EntryIn] = Field(min_length=1, max_length=100)
    model_config = {"json_schema_extra": {"examples": [{
        "stage": "tikuv", "date": "2026-12-16", "entries": [{"worker_id": 7, "qty": 50}]}]}}


class BatchDetail(BatchOut):
    stages: list[StageState]
    works: list[WorkOut]
    takes: list[TakeOut] = Field(default_factory=list, description="Jarayonga o'tkazish yozuvlari")
    defects: list[DefectOut]
    cost: CostOut | None = Field(None, description="Tannarx (faqat boshliqqa, boshqalarga null)")


class OverheadIn(In):
    overhead_uzs: Som = Field(description="1 dona uchun qo'shimcha xarajat (svet, suv, ijara...), so'mda")
    model_config = {"json_schema_extra": {"examples": [{"overhead_uzs": 50000}]}}


class StageWorksOut(Out):
    works: list[WorkOut]
    batch: BatchDetail


# ---------- yordamchilar ----------
def _model(db: Session, model_id: int | None) -> Model | None:
    if model_id is None:
        return None
    return db.get(Model, model_id)


def _active_model(db: Session, model_id: int) -> Model:
    m = db.scalar(select(Model).where(Model.id == model_id, Model.deleted_at.is_(None)))
    if m is None:
        raise validation("Model topilmadi", {"field": "model_id"})
    if not m.is_active:
        raise validation("Model faol emas", {"field": "model_id"})
    return m


def _materials(db: Session, batch: Batch) -> list[MaterialOut]:
    out = []
    for bm in batch.materials:
        r = db.get(RawMaterial, bm.raw_material_id)
        out.append(MaterialOut(raw_material_id=bm.raw_material_id, name=r.name if r else "?",
                               color=r.color if r else None, kg=bm.kg))
    return out


def batch_out(db: Session, b: Batch) -> BatchOut:
    m = _model(db, b.model_id)
    mats = _materials(db, b)
    cutter = db.get(Worker, b.worker_id) if b.worker_id else None
    return BatchOut(id=b.id, code=b.code, filial_id=b.filial_id, model_id=b.model_id, model_name=m.name if m else None,
                    cut_qty=b.cut_qty, status=b.status, worker_id=b.worker_id,
                    worker_name=cutter.full_name if cutter else None, note=b.note, total_kg=sum((x.kg for x in mats), Decimal("0")),
                    materials=mats, created_by=b.created_by, created_at=b.created_at)


def _work_out(w: StageWork, names: dict[int, str], chain: Chain | None = None) -> WorkOut:
    out = WorkOut.model_validate(w)
    out.worker_name = names.get(w.worker_id)
    if out.next_stage is None and chain is not None:
        out.next_stage = chain.default_next(w.stage)
    return out


def _check_next(chain: Chain, stage: str, nxt: str | None) -> str | None:
    """Topshiriladigan bo'limni tekshiradi; berilmasa modeldagi tartib bo'yicha keyingisi."""
    if stage == "upakovka":
        if nxt is not None:
            raise validation("Upakovkadan keyin mahsulot omborga tushadi, bo'lim tanlanmaydi", {"field": "next_stage"})
        return None
    if nxt is None:
        nxt = chain.default_next(stage)
        if nxt is None:
            raise validation("Keyingi bo'limni tanlang", {"field": "next_stage"})
        return nxt
    if nxt == "bichuv" or nxt == stage:
        raise validation(f"{STAGE_NAMES[stage]}dan keyin {STAGE_NAMES[nxt]}ga topshirib bo'lmaydi",
                         {"field": "next_stage"})
    if nxt not in chain.enabled:
        raise conflict("STAGE_DISABLED", f"{STAGE_NAMES[nxt]} bo'limi bu modelda o'chirilgan", {"stage": nxt})
    return nxt


def _unroute(chain: Chain, sw: StageWork, qty: int) -> None:
    """Yozuvning qty donasini zanjirdan olib tashlaydi (o'chirish/kamaytirish uchun)."""
    chain.done[sw.stage] = chain.done.get(sw.stage, 0) - qty
    d = chain.done_by.setdefault(sw.stage, {})
    d[sw.worker_id] = d.get(sw.worker_id, 0) - qty
    if sw.next_stage is not None:
        r = chain.routed.setdefault(sw.stage, {})
        r[sw.next_stage] = r.get(sw.next_stage, 0) - qty


def cost_out(c: BatchCost) -> CostOut:
    return CostOut(material_uzs=c.material_uzs, cut_qty=c.cut_qty, material_unit_uzs=c.material_unit,
                   stages=[StageCostOut(name=STAGE_NAMES[x["stage"]], **x) for x in c.stages],
                   wages_unit_uzs=c.wages_unit, production_unit_uzs=c.production_unit,
                   overhead_unit_uzs=c.overhead_unit, unit_cost_uzs=c.unit_cost, produced_qty=c.produced_qty,
                   sold_qty=c.sold_qty, available_qty=c.available_qty)


def batch_detail(db: Session, b: Batch, chain: Chain | None = None, show_cost: bool = False) -> BatchDetail:
    m = _model(db, b.model_id)
    chain = chain or load_chain(db, b, m)
    base = batch_out(db, b)
    stages = []
    works = db.scalars(select(StageWork).where(StageWork.batch_id == b.id, StageWork.deleted_at.is_(None))
                       .order_by(StageWork.date, StageWork.id)).all()
    takes = db.scalars(select(StageTake).where(StageTake.batch_id == b.id, StageTake.deleted_at.is_(None))
                       .order_by(StageTake.date, StageTake.id)).all()
    ids = {w.worker_id for w in works} | {t.worker_id for t in takes}
    names = dict(db.execute(select(Worker.id, Worker.full_name).where(Worker.id.in_(ids))).all()) if ids else {}
    for s in chain.stages():
        by = chain.in_process_by(s)
        stages.append(StageState(stage=s, name=STAGE_NAMES[s], done=chain.done.get(s, 0), brak=chain.brak.get(s, 0),
                                 received=None if s == "bichuv" else chain.inflow(s),
                                 in_process=sum(by.values()),
                                 in_process_by=[WorkerQty(worker_id=w, worker_name=names.get(w), qty=q)
                                                for w, q in by.items()],
                                 waiting=None if s == "bichuv" else chain.waiting(s)))
    defects = db.scalars(select(StageDefect).where(StageDefect.batch_id == b.id, StageDefect.deleted_at.is_(None))
                         .order_by(StageDefect.date, StageDefect.id)).all()
    cost = cost_out(batch_costs(db, [b])[b.id]) if show_cost else None
    take_out = []
    for t in takes:
        o = TakeOut.model_validate(t)
        o.worker_name = names.get(t.worker_id)
        take_out.append(o)
    return BatchDetail(**base.model_dump(), stages=stages, works=[_work_out(w, names, chain) for w in works],
                       takes=take_out,
                       defects=[DefectOut.model_validate(d) for d in defects], cost=cost)


def _check_batch_unsold(db: Session, b: Batch, remove: int) -> None:
    """Upakovkani kamaytirish: shu partiyadan sotilmagan qism yetishi kerak."""
    c = batch_costs(db, [b])[b.id]
    if c.available_qty < remove:
        e = insufficient(c.available_qty, remove, "dona")
        e.message = f"Partiya {b.code}: sotilgan mahsulotni kamaytirib bo'lmaydi. {e.message}"
        raise e


def _get_batch(db: Session, batch_id: int) -> Batch:
    b = db.scalar(select(Batch).where(Batch.id == batch_id, Batch.deleted_at.is_(None)))
    if b is None:
        raise not_found("Partiya")
    return b


def _stage_price(m: Model, stage: str) -> int:
    row = next((s for s in m.stages if s.stage == stage), None)
    return stage_rate(m, stage, row.price_uzs if row else 0, row.extra_uzs if row else 0)


def _check_worker(db: Session, worker_id: int, filial_id: int, need_active: bool = True) -> Worker:
    w = db.get(Worker, worker_id)
    if w is None:
        raise validation(f"Hodim topilmadi (id={worker_id})", {"field": "worker_id"})
    if w.filial_id != filial_id:
        raise validation(f"{w.full_name} bu partiya filialida ishlamaydi", {"field": "worker_id"})
    if need_active and not w.is_active:
        raise validation(f"{w.full_name} ishdan bo'shagan", {"field": "worker_id"})
    return w


# ---------- partiyalar ----------
@router.get("/batches", response_model=PageOut[BatchOut], summary="Partiyalar",
            description="Filtr: filial_id, status (open/done), model_id, from, to (ochilgan sana), q (kod).")
def list_batches(
    pg: Page = Depends(), per: Period = Depends(), filial_id: int | None = None,
    status: str | None = Query(None, pattern="^(open|done)$"), model_id: int | None = None, q: str | None = None,
    acc: Access = Depends(access("batches")), db: Session = Depends(get_db),
):
    filial_id = acc.read_filial(filial_id)
    stmt = select(Batch).where(Batch.deleted_at.is_(None))
    if filial_id is not None:
        stmt = stmt.where(Batch.filial_id == filial_id)
    if status:
        stmt = stmt.where(Batch.status == status)
    if model_id:
        stmt = stmt.where(Batch.model_id == model_id)
    if per.from_:
        stmt = stmt.where(func.date(Batch.created_at) >= per.from_)
    if per.to:
        stmt = stmt.where(func.date(Batch.created_at) <= per.to)
    if q:
        stmt = stmt.where(Batch.code.contains(q))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Batch.id.desc()).offset(pg.offset).limit(pg.limit)).all()
    return PageOut(items=_with_progress(db, rows), total=total)


def _with_progress(db: Session, rows: list[Batch]) -> list[BatchOut]:
    """Ro'yxat uchun bosqichlar holati — bitta guruhlangan so'rov bilan (N ta alohida so'rov emas)."""
    ids = [b.id for b in rows]
    done: dict[int, dict[str, int]] = {}
    brak: dict[int, dict[str, int]] = {}
    if ids:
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
    out = []
    for b in rows:
        o = batch_out(db, b)
        chain = Chain(enabled=enabled_stages(_model(db, b.model_id)), done=done.get(b.id, {}),
                      brak=brak.get(b.id, {}), routed=routes.get(b.id, {}), taken=taken.get(b.id, {}),
                      done_by=done_by.get(b.id, {}))
        o.progress = [StageProgress(stage=st, done=chain.done.get(st, 0), brak=chain.brak.get(st, 0),
                                    in_process=chain.in_process(st),
                                    waiting=None if st == "bichuv" else chain.waiting(st)) for st in chain.stages()]
        out.append(o)
    return out


@router.post("/batches", response_model=BatchDetail, status_code=201, summary="Partiya ochish",
             description="Ochilishi bilan har bir lot qoldig'idan ko'rsatilgan kg ayriladi (qator qulflanadi). "
                         "Yetmasa — 409 INSUFFICIENT_STOCK.")
def create_batch(data: BatchIn, acc: Access = Depends(access("batches")), db: Session = Depends(get_db)):
    acc.check_write(data.filial_id)
    filial = db.scalar(select(Filial).where(Filial.id == data.filial_id).with_for_update())
    if filial is None:
        raise validation("Filial topilmadi", {"field": "filial_id"})
    if data.model_id is not None:
        _active_model(db, data.model_id)
    if data.worker_id is not None:
        cutter = _check_worker(db, data.worker_id, data.filial_id)
        if cutter.position != "bichuv":
            raise validation(f"{cutter.full_name} bichuvchi emas", {"field": "worker_id"})
    need: dict[int, Decimal] = {}
    for mat in data.materials:
        need[mat.raw_material_id] = need.get(mat.raw_material_id, Decimal("0")) + mat.kg
    lots = {r.id: r for r in db.scalars(
        select(RawMaterial).where(RawMaterial.id.in_(need), RawMaterial.deleted_at.is_(None))
        .order_by(RawMaterial.id).with_for_update().execution_options(populate_existing=True))}
    for rid, kg in sorted(need.items()):
        r = lots.get(rid)
        if r is None:
            raise validation(f"Xomashyo topilmadi (id={rid})", {"field": "materials"})
        if r.filial_id != data.filial_id:
            raise validation(f"{r.name} boshqa filial omborida", {"field": "materials"})
        if r.remaining_kg < kg:
            e = insufficient(r.remaining_kg, kg, "kg")
            e.details = {**(e.details or {}), "raw_material_id": rid}
            raise e
    seq = (db.scalar(select(func.max(Batch.seq)).where(Batch.filial_id == data.filial_id)) or 0) + 1
    b = Batch(code=f"P{data.filial_id}-{seq:05d}", seq=seq, filial_id=data.filial_id, model_id=data.model_id,
              worker_id=data.worker_id, status="open", note=data.note, created_by=acc.user.id)
    db.add(b)
    db.flush()
    for rid, kg in sorted(need.items()):
        lots[rid].remaining_kg -= kg
        db.add(BatchMaterial(batch_id=b.id, raw_material_id=rid, kg=kg))
    db.flush()
    db.refresh(b)
    total = sum(need.values(), Decimal("0"))
    audit.log(db, acc.user, "create", "batch", b.id, f"Partiya ochdi: {b.code}, {audit.kg(total)} kg xomashyo",
              after=audit.snap(b, {"materials": {str(k): str(v) for k, v in need.items()}}), filial_id=b.filial_id)
    db.commit()
    return batch_detail(db, b, show_cost=acc.user.role == "boss")


@router.get("/batches/{batch_id}", response_model=BatchDetail, summary="Partiya va bosqichlar holati",
            description="Har bir yoqilgan bosqich bo'yicha: bajarilgan, brak, kutayotgan; yozuvlar va braklar.")
def read_batch(batch_id: int, acc: Access = Depends(access("batches")), db: Session = Depends(get_db)):
    b = _get_batch(db, batch_id)
    acc.check_read(b.filial_id)
    return batch_detail(db, b, show_cost=acc.user.role == "boss")


@router.put("/batches/{batch_id}/overhead", response_model=BatchDetail,
            summary="Qo'shimcha xarajat (faqat boshliq)",
            description="Boshliq partiyaning 1 dona mahsulotiga svet, suv va boshqa xarajatlarni qo'shadi. "
                        "Tannarx = ishlab chiqarish (mato + bo'limlar) + shu summa. Shu partiyadan oldin qilingan "
                        "sotuvlarning foydasi ham yangi tannarx bo'yicha qayta hisoblanadi.")
def set_overhead(batch_id: int, data: OverheadIn, acc: Access = Depends(access("batches")),
                 db: Session = Depends(get_db)):
    if acc.user.role != "boss":
        raise forbidden("Tannarxni faqat boshliq o'zgartiradi")
    b = lock_batch(db, batch_id)
    before = audit.snap(b)
    b.overhead_uzs = data.overhead_uzs
    audit.log(db, acc.user, "update", "batch", b.id, f"Qo'shimcha xarajat: {b.code} — 1 dona uchun "
              f"{audit.som(b.overhead_uzs)} so'm", before=before, after=audit.snap(b), filial_id=b.filial_id)
    db.commit()
    return batch_detail(db, b, show_cost=True)


@router.patch("/batches/{batch_id}", response_model=BatchDetail, summary="Partiya modelini yoki izohini o'zgartirish",
              description="Modelni faqat bichuvdan keyingi bosqichlarda hali yozuv (va brak) bo'lmasa o'zgartirish "
                          "mumkin (409 MODEL_LOCKED). Bunda bichuv yozuvlarining stavkasi yangi model bo'yicha qayta "
                          "hisoblanadi.")
def patch_batch(batch_id: int, data: BatchPatch, acc: Access = Depends(access("batches")),
                db: Session = Depends(get_db)):
    b = lock_batch(db, batch_id)
    acc.check_write(b.filial_id)
    check_owner(acc.user, b.created_by)
    fields = data.model_dump(exclude_unset=True)
    before = audit.snap(b)
    if "model_id" in fields and fields["model_id"] != b.model_id:
        if fields["model_id"] is None:
            raise validation("Modelni olib tashlab bo'lmaydi", {"field": "model_id"})
        chain = load_chain(db, b, _model(db, b.model_id))
        later = sum(v for s, v in chain.done.items() if s != "bichuv") + sum(chain.brak.values())
        if later > 0:
            raise conflict("MODEL_LOCKED", "Bichuvdan keyingi bosqichlarda yozuv bor, modelni o'zgartirib bo'lmaydi")
        m = _active_model(db, fields["model_id"])
        b.model_id = m.id
        rate = _stage_price(m, "bichuv")
        for w in db.scalars(select(StageWork).where(StageWork.batch_id == b.id, StageWork.deleted_at.is_(None))):
            w.rate_uzs, w.amount_uzs = rate, rate * w.qty
    if "note" in fields:
        b.note = fields["note"]
    db.flush()
    audit.log(db, acc.user, "update", "batch", b.id, f"Partiyani tahrirladi: {b.code}", before=before,
              after=audit.snap(b), filial_id=b.filial_id)
    db.commit()
    return batch_detail(db, b, show_cost=acc.user.role == "boss")


@router.delete("/batches/{batch_id}", summary="Partiyani o'chirish",
               description="Faqat bichuv yozuvi bo'lmasa; xomashyo qoldiqqa qaytadi.")
def delete_batch(batch_id: int, acc: Access = Depends(access("batches")), db: Session = Depends(get_db)):
    b = lock_batch(db, batch_id)
    acc.check_write(b.filial_id)
    check_owner(acc.user, b.created_by)
    has_work = db.scalar(select(func.count()).select_from(StageWork)
                         .where(StageWork.batch_id == b.id, StageWork.deleted_at.is_(None)))
    has_defect = db.scalar(select(func.count()).select_from(StageDefect)
                           .where(StageDefect.batch_id == b.id, StageDefect.deleted_at.is_(None)))
    if has_work or has_defect:
        raise conflict("HAS_DEPENDENTS", "Partiyada bichuv yozuvi bor, o'chirib bo'lmaydi")
    before = audit.snap(b)
    ids = sorted(bm.raw_material_id for bm in b.materials)
    lots = {r.id: r for r in db.scalars(select(RawMaterial).where(RawMaterial.id.in_(ids)).order_by(RawMaterial.id)
                                        .with_for_update().execution_options(populate_existing=True))}
    for bm in b.materials:
        lots[bm.raw_material_id].remaining_kg += bm.kg
    b.deleted_at = now()
    audit.log(db, acc.user, "delete", "batch", b.id, f"Partiyani o'chirdi: {b.code} (xomashyo qoldiqqa qaytdi)",
              before=before, filial_id=b.filial_id)
    db.commit()
    return {"ok": True}


# ---------- bosqich yozuvlari ----------
@router.post("/batches/{batch_id}/stage-works", response_model=StageWorksOut, status_code=201,
             summary="Bosqich yozuvi (hodim, dona, sana)",
             description="Bichuvdagi birinchi yozuvda model_id majburiy. Son kutayotgandan oshsa — 409 "
                         "STAGE_QTY_EXCEEDED; o'chirilgan bosqichga — 409 STAGE_DISABLED. Stavka yozuvga ko'chiriladi "
                         "(snapshot). Upakovka yozuvi filialning tayyor mahsulot omboriga kirim qilinadi.")
def add_stage_works(batch_id: int, data: StageWorksIn, acc: Access = Depends(access("batches")),
                    db: Session = Depends(get_db)):
    b = lock_batch(db, batch_id)
    acc.check_write(b.filial_id)
    not_future(data.date)
    if data.stage == "bichuv":
        if b.model_id is None:
            if data.model_id is None:
                raise validation("Bichuvdagi birinchi yozuvda model_id majburiy", {"field": "model_id"})
            b.model_id = _active_model(db, data.model_id).id
        elif data.model_id is not None and data.model_id != b.model_id:
            raise conflict("MODEL_LOCKED", "Partiya modeli allaqachon tanlangan. O'zgartirish uchun partiyani "
                           "tahrirlang (PATCH /batches/{id})")
    elif data.model_id is not None and data.model_id != b.model_id:
        raise conflict("MODEL_LOCKED", "Partiya modeli boshqa")
    m = _model(db, b.model_id)
    if m is None:
        raise conflict("STAGE_QTY_EXCEEDED", "Avval bichuv yozuvini kiriting",
                       {"stage": data.stage, "available": 0, "requested": sum(e.qty for e in data.entries)})
    chain = load_chain(db, b, m)
    if data.stage not in chain.stages():
        raise conflict("STAGE_DISABLED", f"{STAGE_NAMES[data.stage]} bosqichi bu modelda o'chirilgan",
                       {"stage": data.stage})
    nxt = _check_next(chain, data.stage, data.next_stage)
    total = sum(e.qty for e in data.entries)
    if data.stage != "bichuv":
        mine = chain.in_process_by(data.stage)
        avail = chain.waiting(data.stage) + sum(mine.get(w, 0) for w in {e.worker_id for e in data.entries})
        if total > avail:
            raise conflict("STAGE_QTY_EXCEEDED",
                           f"{STAGE_NAMES[data.stage]}da {avail} ta kutmoqda, {total} ta kiritildi",
                           {"stage": data.stage, "available": avail, "requested": total})
    rate = _stage_price(m, data.stage)
    names = {}
    created = []
    for e in data.entries:
        w = _check_worker(db, e.worker_id, b.filial_id)
        names[w.id] = w.full_name
        sw = StageWork(batch_id=b.id, stage=data.stage, next_stage=nxt, worker_id=w.id, qty=e.qty, rate_uzs=rate,
                       amount_uzs=rate * e.qty, date=data.date, created_by=acc.user.id)
        db.add(sw)
        created.append(sw)
    db.flush()
    if data.stage == "upakovka":
        for sw in created:
            stock.move(db, acc.user, "filial", b.filial_id, m.id, sw.qty, "production", sw.id, sw.date)
    for sw in created:
        ensure_takes(db, acc.user, chain, b, sw.stage, sw.worker_id, sw.qty, sw.date)
        chain.add(sw.stage, sw.qty, nxt, sw.worker_id)
    chain.check()
    refresh_batch(b, chain)
    to = f" → {STAGE_NAMES[nxt]}" if nxt else ""
    for sw in created:
        audit.log(db, acc.user, "create", "stage_work", sw.id,
                  f"{STAGE_NAMES[sw.stage]}: {names[sw.worker_id]} — {sw.qty} dona{to} ({b.code})",
                  after=audit.snap(sw), filial_id=b.filial_id)
    db.commit()
    return StageWorksOut(works=[_work_out(sw, names, chain) for sw in created], batch=batch_detail(db, b, chain, show_cost=acc.user.role == "boss"))


@router.get("/stage-works", response_model=PageOut[WorkOut], summary="Bosqich yozuvlari ro'yxati",
            description="Filtr: filial_id, batch_id, worker_id, stage, from, to.")
def list_stage_works(
    pg: Page = Depends(), per: Period = Depends(), filial_id: int | None = None, batch_id: int | None = None,
    worker_id: int | None = None, stage: StageCode | None = None,
    acc: Access = Depends(access("batches")), db: Session = Depends(get_db),
):
    filial_id = acc.read_filial(filial_id)
    stmt = (select(StageWork).join(Batch, Batch.id == StageWork.batch_id)
            .where(StageWork.deleted_at.is_(None), Batch.deleted_at.is_(None)))
    if filial_id is not None:
        stmt = stmt.where(Batch.filial_id == filial_id)
    if batch_id:
        stmt = stmt.where(StageWork.batch_id == batch_id)
    if worker_id:
        stmt = stmt.where(StageWork.worker_id == worker_id)
    if stage:
        stmt = stmt.where(StageWork.stage == stage)
    if per.from_:
        stmt = stmt.where(StageWork.date >= per.from_)
    if per.to:
        stmt = stmt.where(StageWork.date <= per.to)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(StageWork.date.desc(), StageWork.id.desc()).offset(pg.offset).limit(pg.limit)).all()
    ids = {w.worker_id for w in rows}
    names = dict(db.execute(select(Worker.id, Worker.full_name).where(Worker.id.in_(ids))).all()) if ids else {}
    return PageOut(items=[_work_out(w, names) for w in rows], total=total)


def _locked_work(db: Session, work_id: int, acc: Access) -> tuple[StageWork, Batch]:
    sw = db.scalar(select(StageWork).where(StageWork.id == work_id, StageWork.deleted_at.is_(None)))
    if sw is None:
        raise not_found("Bosqich yozuvi")
    b = lock_batch(db, sw.batch_id)
    db.refresh(sw)
    if sw.deleted_at is not None:
        raise not_found("Bosqich yozuvi")
    acc.check_write(b.filial_id)
    check_owner(acc.user, sw.created_by)
    return sw, b


@router.patch("/stage-works/{work_id}", response_model=WorkOut, summary="Bosqich yozuvini tahrirlash",
              description="Keyingi bosqich soni manfiyga tushsa — 409. Stavka o'zgarmaydi (snapshot).")
def patch_stage_work(work_id: int, data: StageWorkPatch, acc: Access = Depends(access("batches")),
                     db: Session = Depends(get_db)):
    sw, b = _locked_work(db, work_id, acc)
    fields = data.model_dump(exclude_unset=True)
    for k in fields:
        if fields[k] is None:
            raise validation(f"{k} bo'sh bo'lishi mumkin emas", {"field": k})
    before = audit.snap(sw)
    m = _model(db, b.model_id)
    chain = load_chain(db, b, m)
    if "worker_id" in fields and fields["worker_id"] != sw.worker_id:
        _check_worker(db, fields["worker_id"], b.filial_id, need_active=False)
        _unroute(chain, sw, sw.qty)
        release_takes(db, acc.user, chain, b, sw.stage, sw.worker_id, sw.qty, sw.date)
        sw.worker_id = fields["worker_id"]
        ensure_takes(db, acc.user, chain, b, sw.stage, sw.worker_id, sw.qty, sw.date)
        chain.add(sw.stage, sw.qty, sw.next_stage, sw.worker_id)
        chain.check()
    if "date" in fields:
        sw.date = not_future(fields["date"])
    if "next_stage" in fields and fields["next_stage"] != (sw.next_stage or chain.default_next(sw.stage)):
        nxt = _check_next(chain, sw.stage, fields["next_stage"])
        _unroute(chain, sw, sw.qty)
        sw.next_stage = nxt
        chain.add(sw.stage, sw.qty, nxt, sw.worker_id)
        chain.check()
        refresh_batch(b, chain)
    if "qty" in fields and fields["qty"] != sw.qty:
        delta = fields["qty"] - sw.qty
        _unroute(chain, sw, sw.qty)
        if delta < 0:
            release_takes(db, acc.user, chain, b, sw.stage, sw.worker_id, -delta, sw.date)
            ensure_takes(db, acc.user, chain, b, sw.stage, sw.worker_id, fields["qty"], sw.date)
        else:
            ensure_takes(db, acc.user, chain, b, sw.stage, sw.worker_id, fields["qty"], sw.date)
        chain.add(sw.stage, fields["qty"], sw.next_stage, sw.worker_id)
        chain.check()
        if sw.stage == "upakovka" and m is not None:
            if delta < 0:
                _check_batch_unsold(db, b, -delta)
            stock.move(db, acc.user, "filial", b.filial_id, m.id, delta, "production", sw.id, sw.date)
        sw.qty = fields["qty"]
        sw.amount_uzs = sw.rate_uzs * sw.qty
        refresh_batch(b, chain)
    worker = db.get(Worker, sw.worker_id)
    audit.log(db, acc.user, "update", "stage_work", sw.id,
              f"{STAGE_NAMES[sw.stage]} yozuvini tahrirladi: {worker.full_name if worker else ''} — {sw.qty} dona "
              f"({b.code})", before=before, after=audit.snap(sw), filial_id=b.filial_id)
    db.commit()
    return _work_out(sw, {sw.worker_id: worker.full_name if worker else ""}, chain)


@router.delete("/stage-works/{work_id}", summary="Bosqich yozuvini o'chirish",
               description="Keyingi bosqich soni manfiyga tushsa — 409 STAGE_QTY_EXCEEDED. Upakovka yozuvi "
                           "o'chirilsa, ombordan ayriladi (yetmasa — 409 INSUFFICIENT_STOCK).")
def delete_stage_work(work_id: int, acc: Access = Depends(access("batches")), db: Session = Depends(get_db)):
    sw, b = _locked_work(db, work_id, acc)
    m = _model(db, b.model_id)
    chain = load_chain(db, b, m)
    _unroute(chain, sw, sw.qty)
    release_takes(db, acc.user, chain, b, sw.stage, sw.worker_id, sw.qty, sw.date)
    chain.check()
    if sw.stage == "upakovka" and m is not None:
        _check_batch_unsold(db, b, sw.qty)
        stock.move(db, acc.user, "filial", b.filial_id, m.id, -sw.qty, "production", sw.id, sw.date)
    before = audit.snap(sw)
    sw.deleted_at = now()
    refresh_batch(b, chain)
    audit.log(db, acc.user, "delete", "stage_work", sw.id,
              f"{STAGE_NAMES[sw.stage]} yozuvini o'chirdi: {sw.qty} dona ({b.code})", before=before,
              filial_id=b.filial_id)
    db.commit()
    return {"ok": True}


# ---------- jarayonga o'tkazish ----------
@router.post("/batches/{batch_id}/takes", response_model=BatchDetail, status_code=201,
             summary="Jarayonga o'tkazish (hodim ishni oldi)",
             description="Bo'limda kutayotgan ishdan hodimga beriladi: Berildi → Jarayonda → Bajarildi. Son "
                         "kutayotgandan oshmaydi (409 STAGE_QTY_EXCEEDED). Bichuvda yo'q. Ish haqi faqat "
                         "'Bajarildi'dan hisoblanadi; hodim 'Bajarildi' qilganda avval o'zidagi jarayondagi ishdan "
                         "ayriladi.")
def add_takes(batch_id: int, data: TakesIn, acc: Access = Depends(access("batches")), db: Session = Depends(get_db)):
    b = lock_batch(db, batch_id)
    acc.check_write(b.filial_id)
    not_future(data.date)
    if data.stage == "bichuv":
        raise validation("Bichuvda jarayonga o'tkazish yo'q", {"field": "stage"})
    m = _model(db, b.model_id)
    chain = load_chain(db, b, m)
    if m is None or data.stage not in chain.stages():
        raise conflict("STAGE_DISABLED", f"{STAGE_NAMES[data.stage]} bosqichi bu modelda o'chirilgan",
                       {"stage": data.stage})
    total = sum(e.qty for e in data.entries)
    avail = chain.waiting(data.stage)
    if total > avail:
        raise conflict("STAGE_QTY_EXCEEDED", f"{STAGE_NAMES[data.stage]}da {avail} ta kutmoqda, {total} ta berildi",
                       {"stage": data.stage, "available": avail, "requested": total})
    names = {}
    for e in data.entries:
        w = _check_worker(db, e.worker_id, b.filial_id)
        names[w.id] = w.full_name
        t = StageTake(batch_id=b.id, stage=data.stage, worker_id=w.id, qty=e.qty, date=data.date,
                      created_by=acc.user.id)
        db.add(t)
        db.flush()
        audit.log(db, acc.user, "create", "stage_take", t.id,
                  f"Jarayonga: {STAGE_NAMES[t.stage]} — {names[w.id]}, {t.qty} dona ({b.code})",
                  after=audit.snap(t), filial_id=b.filial_id)
    db.commit()
    return batch_detail(db, b, show_cost=acc.user.role == "boss")


@router.delete("/takes/{take_id}", summary="Jarayonga o'tkazishni bekor qilish",
               description="Hodim olgan (hali bajarilmagan) ish yana 'Kutmoqda'ga qaytadi.")
def delete_take(take_id: int, acc: Access = Depends(access("batches")), db: Session = Depends(get_db)):
    t = db.scalar(select(StageTake).where(StageTake.id == take_id, StageTake.deleted_at.is_(None)))
    if t is None:
        raise not_found("Jarayon yozuvi")
    b = lock_batch(db, t.batch_id)
    db.refresh(t)
    acc.check_write(b.filial_id)
    check_owner(acc.user, t.created_by)
    before = audit.snap(t)
    t.deleted_at = now()
    db.flush()
    refresh_batch(b, load_chain(db, b, _model(db, b.model_id)))
    audit.log(db, acc.user, "delete", "stage_take", t.id, f"Jarayondan qaytardi: {STAGE_NAMES[t.stage]} — "
              f"{t.qty} dona ({b.code})", before=before, filial_id=b.filial_id)
    db.commit()
    return {"ok": True}


# ---------- brak ----------
@router.post("/batches/{batch_id}/defects", response_model=DefectOut, status_code=201, summary="Brak yozish",
             description="Brak — shu bosqichda yaroqsiz deb topilgan dona. Kutayotgan sondan oshmaydi. "
                         "Bichuvda brak yozilmaydi (bichilgan yaroqli son kiritiladi). Brak uchun ish haqi yo'q.")
def add_defect(batch_id: int, data: DefectIn, acc: Access = Depends(access("batches")),
               db: Session = Depends(get_db)):
    b = lock_batch(db, batch_id)
    acc.check_write(b.filial_id)
    not_future(data.date)
    if data.stage == "bichuv":
        raise validation("Bichuvda brak yozilmaydi: yaroqli bichilgan sonni kiriting", {"field": "stage"})
    m = _model(db, b.model_id)
    chain = load_chain(db, b, m)
    if m is not None and data.stage not in chain.stages():
        raise conflict("STAGE_DISABLED", f"{STAGE_NAMES[data.stage]} bosqichi bu modelda o'chirilgan",
                       {"stage": data.stage})
    avail = chain.waiting(data.stage) if data.stage in chain.stages() else 0
    if data.qty > avail:
        raise conflict("STAGE_QTY_EXCEEDED", f"{STAGE_NAMES[data.stage]}da {avail} ta kutmoqda, "
                       f"{data.qty} ta brak kiritildi", {"stage": data.stage, "available": avail,
                                                         "requested": data.qty})
    d = StageDefect(batch_id=b.id, stage=data.stage, qty=data.qty, note=data.note, date=data.date,
                    created_by=acc.user.id)
    db.add(d)
    db.flush()
    chain.brak[data.stage] = chain.brak.get(data.stage, 0) + data.qty
    refresh_batch(b, chain)
    audit.log(db, acc.user, "create", "defect", d.id, f"Brak: {STAGE_NAMES[d.stage]} — {d.qty} dona ({b.code}): "
              f"{d.note}", after=audit.snap(d), filial_id=b.filial_id)
    db.commit()
    return d


@router.delete("/defects/{defect_id}", summary="Brakni o'chirish")
def delete_defect(defect_id: int, acc: Access = Depends(access("batches")), db: Session = Depends(get_db)):
    d = db.scalar(select(StageDefect).where(StageDefect.id == defect_id, StageDefect.deleted_at.is_(None)))
    if d is None:
        raise not_found("Brak")
    b = lock_batch(db, d.batch_id)
    db.refresh(d)
    acc.check_write(b.filial_id)
    check_owner(acc.user, d.created_by)
    before = audit.snap(d)
    d.deleted_at = now()
    db.flush()
    refresh_batch(b, load_chain(db, b, _model(db, b.model_id)))
    audit.log(db, acc.user, "delete", "defect", d.id, f"Brakni o'chirdi: {STAGE_NAMES[d.stage]} — {d.qty} dona "
              f"({b.code})", before=before, filial_id=b.filial_id)
    db.commit()
    return {"ok": True}
