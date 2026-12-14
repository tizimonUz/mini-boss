"""Oylik va avans.

qoldiq = Σ(dona × stavka) − Σ avans − Σ berilgan oylik  (hodim ishga kirgandan beri, date bo'yicha).
Davr — kalendar oyi. Manfiy qoldiq — hodimning qarzi (taqiqlanmaydi, warning: NEGATIVE_BALANCE).
"""
import calendar
from datetime import date

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app import audit
from app.config import now
from app.db import get_db
from app.deps import Page, Period, access, not_future
from app.errors import not_found, validation
from app.models import (
    STAGE_NAMES,
    Advance,
    Batch,
    Model,
    SalaryPayment,
    StageWork,
    Worker,
)
from app.perms import Access, check_owner
from app.schemas import (
    Day,
    In,
    Month,
    Note,
    Out,
    PageOut,
    PosSom,
    StageCode,
    TkDateTime,
)

router = APIRouter(tags=["Oylik va avans"])


class AdvanceIn(In):
    worker_id: int
    amount_uzs: PosSom
    date: date
    note: Note | None = None
    model_config = {"json_schema_extra": {"examples": [{
        "worker_id": 7, "amount_uzs": 300000, "date": "2026-12-14", "note": "Dori uchun"}]}}


class AdvancePatch(In):
    amount_uzs: PosSom | None = None
    date: Day | None = None
    note: Note | None = None


class AdvanceOut(Out):
    id: int
    worker_id: int
    worker_name: str | None = None
    amount_uzs: int
    date: date
    note: str | None
    created_by: int | None
    created_at: TkDateTime
    balance_uzs: int | None = Field(None, description="Hodimning shu yozuvdan keyingi umumiy qoldig'i")
    warning: str | None = Field(None, description="NEGATIVE_BALANCE — qoldiq manfiy (hodim qarzi)")


class PaymentIn(In):
    worker_id: int
    period: Month = Field(examples=["2026-12"])
    amount_uzs: PosSom
    date: date
    note: Note | None = None
    model_config = {"json_schema_extra": {"examples": [{
        "worker_id": 7, "period": "2026-12", "amount_uzs": 2450000, "date": "2026-12-31"}]}}


class PaymentOut(Out):
    id: int
    worker_id: int
    worker_name: str | None = None
    period: str
    amount_uzs: int
    date: date
    note: str | None
    created_by: int | None
    created_at: TkDateTime
    balance_uzs: int | None = None
    warning: str | None = None


class PayrollRow(Out):
    worker_id: int
    full_name: str
    filial_id: int
    position: StageCode
    is_active: bool
    opening_uzs: int = Field(description="O'tgan oydan qoldiq")
    qty: int = Field(description="Shu oy bajargan dona")
    earned_uzs: int = Field(description="Shu oy ishlagani")
    advances_uzs: int
    paid_uzs: int
    closing_uzs: int = Field(description="Oy oxiridagi qoldiq (manfiy — qarz)")


class PayrollOut(Out):
    month: str
    filial_id: int | None
    rows: list[PayrollRow]
    totals: dict[str, int]


class WorkLine(Out):
    id: int
    date: date
    batch_id: int
    batch_code: str
    model_id: int | None
    model_name: str | None
    stage: StageCode
    stage_name: str
    qty: int
    rate_uzs: int
    amount_uzs: int


class WorkerPayrollOut(Out):
    month: str
    summary: PayrollRow
    works: list[WorkLine]
    advances: list[AdvanceOut]
    payments: list[PaymentOut]


# ---------- yordamchilar ----------
def month_range(month: str) -> tuple[date, date]:
    y, m = int(month[:4]), int(month[5:7])
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def _worker(db: Session, worker_id: int) -> Worker:
    w = db.get(Worker, worker_id)
    if w is None:
        raise not_found("Hodim")
    return w


def _sums(db: Session, start: date, end: date, worker_ids: list[int] | None = None, filial_id: int | None = None):
    """worker_id -> {before, in, qty} har bir manba uchun (ish, avans, oylik)."""
    def agg(model, amount_col, extra=None):
        cols = [model.worker_id,
                func.coalesce(func.sum(case((model.date < start, amount_col), else_=0)), 0),
                func.coalesce(func.sum(case((and_(model.date >= start, model.date <= end), amount_col), else_=0)), 0)]
        if extra is not None:
            cols.append(func.coalesce(func.sum(case((and_(model.date >= start, model.date <= end), extra),
                                                    else_=0)), 0))
        stmt = select(*cols).where(model.deleted_at.is_(None), model.date <= end).group_by(model.worker_id)
        if model is StageWork:
            stmt = stmt.join(Batch, Batch.id == StageWork.batch_id).where(Batch.deleted_at.is_(None))
        if worker_ids is not None:
            stmt = stmt.where(model.worker_id.in_(worker_ids))
        if filial_id is not None:
            stmt = stmt.where(model.worker_id.in_(select(Worker.id).where(Worker.filial_id == filial_id)))
        return {r[0]: [int(x) for x in r[1:]] for r in db.execute(stmt)}
    return (agg(StageWork, StageWork.amount_uzs, StageWork.qty), agg(Advance, Advance.amount_uzs),
            agg(SalaryPayment, SalaryPayment.amount_uzs))


def _row(w: Worker, works, adv, paid) -> PayrollRow:
    wb, wi, wq = works.get(w.id, [0, 0, 0])
    ab, ai = adv.get(w.id, [0, 0])
    pb, pi = paid.get(w.id, [0, 0])
    opening = wb - ab - pb
    return PayrollRow(worker_id=w.id, full_name=w.full_name, filial_id=w.filial_id, position=w.position,
                      is_active=w.is_active, opening_uzs=opening, qty=wq, earned_uzs=wi, advances_uzs=ai, paid_uzs=pi,
                      closing_uzs=opening + wi - ai - pi)


def balance(db: Session, worker_id: int) -> int:
    far = date(9999, 12, 31)
    works, adv, paid = _sums(db, far, far, [worker_id])
    return works.get(worker_id, [0])[0] - adv.get(worker_id, [0])[0] - paid.get(worker_id, [0])[0]


def _with_balance(out, db: Session, worker_id: int):
    bal = balance(db, worker_id)
    out.balance_uzs = bal
    out.warning = "NEGATIVE_BALANCE" if bal < 0 else None
    return out


# ---------- oylik hisobot ----------
@router.get("/payroll", response_model=PayrollOut, summary="Oylik hisobot, hodim kesimida",
            description="Har bir qator: o'tgan oydan qoldiq, shu oy ishlagani, avans, berilgan oylik, oy oxiridagi "
                        "qoldiq. Faol hodimlar va shu oyda harakati yoki qoldig'i bor ishdan bo'shaganlar.")
def payroll(month: Month = Query(..., examples=["2026-12"]), filial_id: int | None = None,
            acc: Access = Depends(access("payroll")), db: Session = Depends(get_db)):
    filial_id = acc.read_filial(filial_id)
    start, end = month_range(month)
    works, adv, paid = _sums(db, start, end, filial_id=filial_id)
    stmt = select(Worker)
    if filial_id is not None:
        stmt = stmt.where(Worker.filial_id == filial_id)
    rows = []
    for w in db.scalars(stmt.order_by(Worker.filial_id, Worker.full_name, Worker.id)):
        r = _row(w, works, adv, paid)
        hired_later = w.hired_at is not None and w.hired_at > end
        moved = r.earned_uzs or r.advances_uzs or r.paid_uzs or r.opening_uzs
        if (w.is_active and not hired_later) or moved:
            rows.append(r)
    keys = ("opening_uzs", "qty", "earned_uzs", "advances_uzs", "paid_uzs", "closing_uzs")
    totals = {k: sum(getattr(r, k) for r in rows) for k in keys}
    return PayrollOut(month=month, filial_id=filial_id, rows=rows, totals=totals)


@router.get("/payroll/{worker_id}", response_model=WorkerPayrollOut, summary="Hodim tafsiloti",
            description="Sana, partiya, model, bosqich, dona, stavka, summa; avanslar va berilgan oyliklar.")
def worker_payroll(worker_id: int, month: Month = Query(..., examples=["2026-12"]),
                   acc: Access = Depends(access("payroll")), db: Session = Depends(get_db)):
    w = _worker(db, worker_id)
    acc.check_read(w.filial_id)
    start, end = month_range(month)
    works, adv, paid = _sums(db, start, end, [w.id])
    lines = []
    q = (select(StageWork, Batch.code, Batch.model_id, Model.name)
         .join(Batch, Batch.id == StageWork.batch_id).outerjoin(Model, Model.id == Batch.model_id)
         .where(StageWork.worker_id == w.id, StageWork.deleted_at.is_(None), Batch.deleted_at.is_(None),
                StageWork.date >= start, StageWork.date <= end).order_by(StageWork.date, StageWork.id))
    for sw, code, model_id, model_name in db.execute(q):
        lines.append(WorkLine(id=sw.id, date=sw.date, batch_id=sw.batch_id, batch_code=code, model_id=model_id,
                              model_name=model_name, stage=sw.stage, stage_name=STAGE_NAMES[sw.stage], qty=sw.qty,
                              rate_uzs=sw.rate_uzs, amount_uzs=sw.amount_uzs))
    advs = db.scalars(select(Advance).where(Advance.worker_id == w.id, Advance.deleted_at.is_(None),
                                            Advance.date >= start, Advance.date <= end).order_by(Advance.date)).all()
    pays = db.scalars(select(SalaryPayment).where(
        SalaryPayment.worker_id == w.id, SalaryPayment.deleted_at.is_(None), SalaryPayment.date >= start,
        SalaryPayment.date <= end).order_by(SalaryPayment.date)).all()
    return WorkerPayrollOut(
        month=month, summary=_row(w, works, adv, paid), works=lines,
        advances=[AdvanceOut.model_validate(a).model_copy(update={"worker_name": w.full_name}) for a in advs],
        payments=[PaymentOut.model_validate(p).model_copy(update={"worker_name": w.full_name}) for p in pays])


# ---------- avanslar ----------
def _list(db, model, out_cls, acc, pg, per, filial_id, worker_id):
    filial_id = acc.read_filial(filial_id)
    stmt = select(model, Worker.full_name).join(Worker, Worker.id == model.worker_id).where(model.deleted_at.is_(None))
    if filial_id is not None:
        stmt = stmt.where(Worker.filial_id == filial_id)
    if worker_id:
        stmt = stmt.where(model.worker_id == worker_id)
    if per.from_:
        stmt = stmt.where(model.date >= per.from_)
    if per.to:
        stmt = stmt.where(model.date <= per.to)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(model.date.desc(), model.id.desc()).offset(pg.offset).limit(pg.limit)).all()
    return PageOut(items=[out_cls.model_validate(r).model_copy(update={"worker_name": n}) for r, n in rows],
                   total=total)


@router.get("/advances", response_model=PageOut[AdvanceOut], summary="Avanslar",
            description="Filtr: filial_id, worker_id, from, to.")
def list_advances(pg: Page = Depends(), per: Period = Depends(), filial_id: int | None = None,
                  worker_id: int | None = None, acc: Access = Depends(access("payroll")),
                  db: Session = Depends(get_db)):
    return _list(db, Advance, AdvanceOut, acc, pg, per, filial_id, worker_id)


@router.post("/advances", response_model=AdvanceOut, status_code=201, summary="Avans berish (so'mda)",
             description="Filial manageri yoki boshliq. Qoldiq manfiy bo'lsa ham saqlanadi, javobda "
                         "warning: NEGATIVE_BALANCE.")
def create_advance(data: AdvanceIn, acc: Access = Depends(access("payroll")), db: Session = Depends(get_db)):
    w = _worker(db, data.worker_id)
    acc.check_write(w.filial_id)
    not_future(data.date)
    db.scalar(select(Worker.id).where(Worker.id == w.id).with_for_update())
    a = Advance(worker_id=w.id, amount_uzs=data.amount_uzs, date=data.date, note=data.note, created_by=acc.user.id)
    db.add(a)
    db.flush()
    audit.log(db, acc.user, "create", "advance", a.id, f"Avans berdi: {w.full_name} — {audit.som(a.amount_uzs)} so'm",
              after=audit.snap(a), filial_id=w.filial_id)
    db.commit()
    return _with_balance(AdvanceOut.model_validate(a).model_copy(update={"worker_name": w.full_name}), db, w.id)


def _get_adv(db: Session, aid: int) -> Advance:
    a = db.scalar(select(Advance).where(Advance.id == aid, Advance.deleted_at.is_(None)).with_for_update())
    if a is None:
        raise not_found("Avans")
    return a


@router.patch("/advances/{aid}", response_model=AdvanceOut, summary="Avansni tahrirlash")
def patch_advance(aid: int, data: AdvancePatch, acc: Access = Depends(access("payroll")),
                  db: Session = Depends(get_db)):
    a = _get_adv(db, aid)
    w = _worker(db, a.worker_id)
    acc.check_write(w.filial_id)
    check_owner(acc.user, a.created_by)
    fields = data.model_dump(exclude_unset=True)
    for k in ("amount_uzs", "date"):
        if k in fields and fields[k] is None:
            raise validation(f"{k} bo'sh bo'lishi mumkin emas", {"field": k})
    if "date" in fields:
        not_future(fields["date"])
    before = audit.snap(a)
    for k, v in fields.items():
        setattr(a, k, v)
    audit.log(db, acc.user, "update", "advance", a.id, f"Avansni tahrirladi: {w.full_name} — "
              f"{audit.som(a.amount_uzs)} so'm", before=before, after=audit.snap(a), filial_id=w.filial_id)
    db.commit()
    return _with_balance(AdvanceOut.model_validate(a).model_copy(update={"worker_name": w.full_name}), db, w.id)


@router.delete("/advances/{aid}", summary="Avansni o'chirish")
def delete_advance(aid: int, acc: Access = Depends(access("payroll")), db: Session = Depends(get_db)):
    a = _get_adv(db, aid)
    w = _worker(db, a.worker_id)
    acc.check_write(w.filial_id)
    check_owner(acc.user, a.created_by)
    before = audit.snap(a)
    a.deleted_at = now()
    audit.log(db, acc.user, "delete", "advance", a.id, f"Avansni o'chirdi: {w.full_name} — "
              f"{audit.som(a.amount_uzs)} so'm", before=before, filial_id=w.filial_id)
    db.commit()
    return {"ok": True}


# ---------- berilgan oylik ----------
@router.get("/salary-payments", response_model=PageOut[PaymentOut], summary="Berilgan oyliklar",
            description="Filtr: filial_id, worker_id, from, to.")
def list_payments(pg: Page = Depends(), per: Period = Depends(), filial_id: int | None = None,
                  worker_id: int | None = None, acc: Access = Depends(access("payroll")),
                  db: Session = Depends(get_db)):
    return _list(db, SalaryPayment, PaymentOut, acc, pg, per, filial_id, worker_id)


@router.post("/salary-payments", response_model=PaymentOut, status_code=201, summary="Oylik berish",
             description="Hodim, davr (YYYY-MM), summa, sana. Ilova summani qoldiqqa teng qilib taklif qiladi "
                         "(GET /payroll/{worker_id} → summary.closing_uzs). Qoldiq manfiy bo'lsa — "
                         "warning: NEGATIVE_BALANCE.")
def create_payment(data: PaymentIn, acc: Access = Depends(access("payroll")), db: Session = Depends(get_db)):
    w = _worker(db, data.worker_id)
    acc.check_write(w.filial_id)
    not_future(data.date)
    db.scalar(select(Worker.id).where(Worker.id == w.id).with_for_update())
    p = SalaryPayment(worker_id=w.id, period=data.period, amount_uzs=data.amount_uzs, date=data.date, note=data.note,
                      created_by=acc.user.id)
    db.add(p)
    db.flush()
    audit.log(db, acc.user, "create", "salary_payment", p.id, f"Oylik berdi: {w.full_name} — "
              f"{audit.som(p.amount_uzs)} so'm ({p.period})", after=audit.snap(p), filial_id=w.filial_id)
    db.commit()
    return _with_balance(PaymentOut.model_validate(p).model_copy(update={"worker_name": w.full_name}), db, w.id)


@router.delete("/salary-payments/{pid}", summary="Berilgan oylikni o'chirish")
def delete_payment(pid: int, acc: Access = Depends(access("payroll")), db: Session = Depends(get_db)):
    p = db.scalar(select(SalaryPayment).where(SalaryPayment.id == pid, SalaryPayment.deleted_at.is_(None))
                  .with_for_update())
    if p is None:
        raise not_found("Oylik to'lovi")
    w = _worker(db, p.worker_id)
    acc.check_write(w.filial_id)
    check_owner(acc.user, p.created_by)
    before = audit.snap(p)
    p.deleted_at = now()
    audit.log(db, acc.user, "delete", "salary_payment", p.id, f"Oylik to'lovini o'chirdi: {w.full_name} — "
              f"{audit.som(p.amount_uzs)} so'm", before=before, filial_id=w.filial_id)
    db.commit()
    return {"ok": True}


