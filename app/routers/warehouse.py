"""Xomashyo (lotlar) va xarajatlar."""
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import audit
from app.config import now
from app.currency import to_uzs
from app.db import get_db
from app.deps import Page, Period, access, not_future
from app.errors import conflict, not_found, validation
from app.models import Batch, BatchMaterial, Expense, Filial, RawMaterial
from app.perms import Access, check_owner
from app.schemas import (
    Currency,
    Day,
    In,
    Kg,
    KgOut,
    Money,
    MoneyOut,
    Name,
    Note,
    Ok,
    Out,
    PageOut,
    ShortText,
    TkDateTime,
)

router = APIRouter(tags=["Ombor: xomashyo va xarajat"])


# ---------- sxemalar ----------
class RawIn(In):
    filial_id: int
    name: Name
    color: ShortText | None = None
    weight_kg: Kg
    price_per_kg: Money
    currency: Currency = "UZS"
    date: date
    note: Note | None = None
    model_config = {"json_schema_extra": {"examples": [{
        "filial_id": 1, "name": "Paxta futer", "color": "qora", "weight_kg": "120.500", "price_per_kg": "4.20",
        "currency": "USD", "date": "2026-12-14", "note": "Toshkentdan"}]}}


class RawPatch(In):
    filial_id: int | None = None
    name: Name | None = None
    color: ShortText | None = None
    weight_kg: Kg | None = None
    price_per_kg: Money | None = None
    currency: Currency | None = None
    date: Day | None = None
    note: Note | None = None


class RawOut(Out):
    id: int
    filial_id: int
    name: str
    color: str | None
    weight_kg: KgOut
    remaining_kg: KgOut
    used_kg: KgOut = Decimal("0")
    price_per_kg: MoneyOut
    currency: str
    rate: MoneyOut | None
    rate_is_fallback: bool
    total_uzs: int
    date: date
    note: str | None
    created_by: int | None
    created_at: TkDateTime


class ExpenseIn(In):
    filial_id: int
    name: Name
    amount: Money
    currency: Currency = "UZS"
    date: date
    note: Note | None = None
    model_config = {"json_schema_extra": {"examples": [{
        "filial_id": 2, "name": "Ip", "amount": "150000", "currency": "UZS", "date": "2026-12-14"}]}}


class ExpensePatch(In):
    filial_id: int | None = None
    name: Name | None = None
    amount: Money | None = None
    currency: Currency | None = None
    date: Day | None = None
    note: Note | None = None


class ExpenseOut(Out):
    id: int
    filial_id: int
    name: str
    amount: MoneyOut
    currency: str
    rate: MoneyOut | None
    rate_is_fallback: bool
    amount_uzs: int
    date: date
    note: str | None
    created_by: int | None
    created_at: TkDateTime


# ---------- yordamchilar ----------
def _filial(db: Session, filial_id: int) -> Filial:
    f = db.get(Filial, filial_id)
    if f is None:
        raise validation("Filial topilmadi", {"field": "filial_id"})
    return f


def _no_nulls(fields: dict, keys: tuple[str, ...]) -> None:
    for k in keys:
        if k in fields and fields[k] is None:
            raise validation(f"{k} bo'sh bo'lishi mumkin emas", {"field": k})


def _raw_out(r: RawMaterial) -> RawOut:
    out = RawOut.model_validate(r)
    out.used_kg = r.weight_kg - r.remaining_kg
    return out


def _raw_used_in_batches(db: Session, raw_id: int) -> bool:
    return db.scalar(
        select(func.count()).select_from(BatchMaterial).join(Batch, Batch.id == BatchMaterial.batch_id)
        .where(BatchMaterial.raw_material_id == raw_id, Batch.deleted_at.is_(None))
    ) > 0


def _get_raw(db: Session, raw_id: int, lock: bool = False) -> RawMaterial:
    stmt = select(RawMaterial).where(RawMaterial.id == raw_id, RawMaterial.deleted_at.is_(None))
    if lock:
        stmt = stmt.with_for_update()
    r = db.scalar(stmt)
    if r is None:
        raise not_found("Xomashyo")
    return r


# ---------- xomashyo ----------
@router.get("/raw-materials", response_model=PageOut[RawOut], summary="Xomashyo lotlari",
            description="Filtr: in_stock (qoldig'i bor), filial_id, from, to (kirim sanasi), q (nomi/rangi).")
def list_raw(
    pg: Page = Depends(), per: Period = Depends(), filial_id: int | None = None, in_stock: bool | None = None,
    q: str | None = Query(None), acc: Access = Depends(access("raw_materials")), db: Session = Depends(get_db),
):
    filial_id = acc.read_filial(filial_id)
    stmt = select(RawMaterial).where(RawMaterial.deleted_at.is_(None))
    if filial_id is not None:
        stmt = stmt.where(RawMaterial.filial_id == filial_id)
    if in_stock is True:
        stmt = stmt.where(RawMaterial.remaining_kg > 0)
    elif in_stock is False:
        stmt = stmt.where(RawMaterial.remaining_kg <= 0)
    if per.from_:
        stmt = stmt.where(RawMaterial.date >= per.from_)
    if per.to:
        stmt = stmt.where(RawMaterial.date <= per.to)
    if q:
        stmt = stmt.where(or_(RawMaterial.name.contains(q), RawMaterial.color.contains(q)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(RawMaterial.date.desc(), RawMaterial.id.desc())
                      .offset(pg.offset).limit(pg.limit)).all()
    return PageOut(items=[_raw_out(r) for r in rows], total=total)


@router.get("/raw-materials/{raw_id}", response_model=RawOut, summary="Xomashyo loti")
def get_raw(raw_id: int, acc: Access = Depends(access("raw_materials")), db: Session = Depends(get_db)):
    r = _get_raw(db, raw_id)
    acc.check_read(r.filial_id)
    return _raw_out(r)


@router.post("/raw-materials", response_model=RawOut, status_code=201, summary="Xomashyo kirimi (lot)",
             description="Narx 1 kg uchun. Jami = kg × narx (× kurs, agar USD). Kg majburiy.")
def create_raw(data: RawIn, acc: Access = Depends(access("raw_materials")), db: Session = Depends(get_db)):
    acc.check_write(data.filial_id)
    _filial(db, data.filial_id)
    not_future(data.date)
    conv = to_uzs(db, data.price_per_kg, data.currency, data.date, multiplier=data.weight_kg)
    r = RawMaterial(filial_id=data.filial_id, name=data.name, color=data.color, weight_kg=data.weight_kg,
                    remaining_kg=data.weight_kg, price_per_kg=data.price_per_kg, currency=data.currency,
                    rate=conv.rate, rate_is_fallback=conv.is_fallback, total_uzs=conv.uzs, date=data.date,
                    note=data.note, created_by=acc.user.id)
    db.add(r)
    db.flush()
    audit.log(db, acc.user, "create", "raw_material", r.id,
              f"Xomashyo qo'shdi: {r.name}, {audit.kg(r.weight_kg)} kg", after=audit.snap(r), filial_id=r.filial_id)
    db.commit()
    return _raw_out(r)


@router.patch("/raw-materials/{raw_id}", response_model=RawOut, summary="Xomashyoni tahrirlash",
              description="Kg ishlatilgan miqdordan kam qilib bo'lmaydi. Partiyaga berilgan lot filiali o'zgarmaydi.")
def patch_raw(raw_id: int, data: RawPatch, acc: Access = Depends(access("raw_materials")),
              db: Session = Depends(get_db)):
    r = _get_raw(db, raw_id, lock=True)
    acc.check_write(r.filial_id)
    check_owner(acc.user, r.created_by)
    fields = data.model_dump(exclude_unset=True)
    _no_nulls(fields, ("filial_id", "name", "weight_kg", "price_per_kg", "currency", "date"))
    before = audit.snap(r)
    used = r.weight_kg - r.remaining_kg
    if "filial_id" in fields and fields["filial_id"] != r.filial_id:
        acc.check_write(fields["filial_id"])
        _filial(db, fields["filial_id"])
        if _raw_used_in_batches(db, r.id):
            raise conflict("HAS_DEPENDENTS", "Partiyaga berilgan lotning filialini o'zgartirib bo'lmaydi")
    if "date" in fields:
        not_future(fields["date"])
    if "weight_kg" in fields and fields["weight_kg"] < used:
        raise conflict("INSUFFICIENT_STOCK",
                       f"Kg ni ishlatilgan miqdordan kam qilib bo'lmaydi: {audit.kg(used)} kg ishlatilgan",
                       {"used": str(used), "requested": str(fields["weight_kg"])})
    for k, v in fields.items():
        setattr(r, k, v)
    r.remaining_kg = r.weight_kg - used
    if fields.keys() & {"weight_kg", "price_per_kg", "currency", "date"}:
        conv = to_uzs(db, r.price_per_kg, r.currency, r.date, multiplier=r.weight_kg)
        r.rate, r.rate_is_fallback, r.total_uzs = conv.rate, conv.is_fallback, conv.uzs
    audit.log(db, acc.user, "update", "raw_material", r.id, f"Xomashyoni tahrirladi: {r.name}",
              before=before, after=audit.snap(r), filial_id=r.filial_id)
    db.commit()
    return _raw_out(r)


@router.delete("/raw-materials/{raw_id}", response_model=Ok, summary="Xomashyoni o'chirish",
               description="Partiyaga berilgan lot o'chirilmaydi (409 HAS_DEPENDENTS).")
def delete_raw(raw_id: int, acc: Access = Depends(access("raw_materials")), db: Session = Depends(get_db)):
    r = _get_raw(db, raw_id, lock=True)
    acc.check_write(r.filial_id)
    check_owner(acc.user, r.created_by)
    if _raw_used_in_batches(db, r.id):
        raise conflict("HAS_DEPENDENTS", "Bu lot partiyaga berilgan, o'chirib bo'lmaydi")
    before = audit.snap(r)
    r.deleted_at = now()
    audit.log(db, acc.user, "delete", "raw_material", r.id, f"Xomashyoni o'chirdi: {r.name}, "
              f"{audit.kg(r.weight_kg)} kg", before=before, filial_id=r.filial_id)
    db.commit()
    return Ok()


# ---------- xarajatlar ----------
def _get_expense(db: Session, eid: int, lock: bool = False) -> Expense:
    stmt = select(Expense).where(Expense.id == eid, Expense.deleted_at.is_(None))
    if lock:
        stmt = stmt.with_for_update()
    e = db.scalar(stmt)
    if e is None:
        raise not_found("Xarajat")
    return e


@router.get("/expenses", response_model=PageOut[ExpenseOut], summary="Xarajatlar")
def list_expenses(
    pg: Page = Depends(), per: Period = Depends(), filial_id: int | None = None, q: str | None = Query(None),
    acc: Access = Depends(access("expenses")), db: Session = Depends(get_db),
):
    filial_id = acc.read_filial(filial_id)
    stmt = select(Expense).where(Expense.deleted_at.is_(None))
    if filial_id is not None:
        stmt = stmt.where(Expense.filial_id == filial_id)
    if per.from_:
        stmt = stmt.where(Expense.date >= per.from_)
    if per.to:
        stmt = stmt.where(Expense.date <= per.to)
    if q:
        stmt = stmt.where(or_(Expense.name.contains(q), Expense.note.contains(q)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Expense.date.desc(), Expense.id.desc()).offset(pg.offset).limit(pg.limit)).all()
    return PageOut(items=[ExpenseOut.model_validate(e) for e in rows], total=total)


@router.get("/expenses/{eid}", response_model=ExpenseOut, summary="Xarajat")
def get_expense(eid: int, acc: Access = Depends(access("expenses")), db: Session = Depends(get_db)):
    e = _get_expense(db, eid)
    acc.check_read(e.filial_id)
    return e


@router.post("/expenses", response_model=ExpenseOut, status_code=201, summary="Xarajat qo'shish")
def create_expense(data: ExpenseIn, acc: Access = Depends(access("expenses")), db: Session = Depends(get_db)):
    acc.check_write(data.filial_id)
    _filial(db, data.filial_id)
    not_future(data.date)
    conv = to_uzs(db, data.amount, data.currency, data.date)
    e = Expense(filial_id=data.filial_id, name=data.name, amount=data.amount, currency=data.currency, rate=conv.rate,
                rate_is_fallback=conv.is_fallback, amount_uzs=conv.uzs, date=data.date, note=data.note,
                created_by=acc.user.id)
    db.add(e)
    db.flush()
    audit.log(db, acc.user, "create", "expense", e.id, f"Xarajat qo'shdi: {e.name}, {audit.som(e.amount_uzs)} so'm",
              after=audit.snap(e), filial_id=e.filial_id)
    db.commit()
    return e


@router.patch("/expenses/{eid}", response_model=ExpenseOut, summary="Xarajatni tahrirlash")
def patch_expense(eid: int, data: ExpensePatch, acc: Access = Depends(access("expenses")),
                  db: Session = Depends(get_db)):
    e = _get_expense(db, eid, lock=True)
    acc.check_write(e.filial_id)
    check_owner(acc.user, e.created_by)
    fields = data.model_dump(exclude_unset=True)
    _no_nulls(fields, ("filial_id", "name", "amount", "currency", "date"))
    if "filial_id" in fields:
        acc.check_write(fields["filial_id"])
        _filial(db, fields["filial_id"])
    if "date" in fields:
        not_future(fields["date"])
    before = audit.snap(e)
    for k, v in fields.items():
        setattr(e, k, v)
    if fields.keys() & {"amount", "currency", "date"}:
        conv = to_uzs(db, e.amount, e.currency, e.date)
        e.rate, e.rate_is_fallback, e.amount_uzs = conv.rate, conv.is_fallback, conv.uzs
    audit.log(db, acc.user, "update", "expense", e.id, f"Xarajatni tahrirladi: {e.name}", before=before,
              after=audit.snap(e), filial_id=e.filial_id)
    db.commit()
    return e


@router.delete("/expenses/{eid}", response_model=Ok, summary="Xarajatni o'chirish")
def delete_expense(eid: int, acc: Access = Depends(access("expenses")), db: Session = Depends(get_db)):
    e = _get_expense(db, eid, lock=True)
    acc.check_write(e.filial_id)
    check_owner(acc.user, e.created_by)
    before = audit.snap(e)
    e.deleted_at = now()
    audit.log(db, acc.user, "delete", "expense", e.id, f"Xarajatni o'chirdi: {e.name}, {audit.som(e.amount_uzs)} so'm",
              before=before, filial_id=e.filial_id)
    db.commit()
    return Ok()
