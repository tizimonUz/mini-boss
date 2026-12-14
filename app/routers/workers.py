from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import audit
from app.config import today
from app.db import get_db
from app.deps import Page, access
from app.errors import not_found, validation
from app.models import STAGE_NAMES, Filial, Worker
from app.perms import Access
from app.phone import clean as clean_phone
from app.schemas import In, Name, Out, PageOut, Phone, StageCode, TkDateTime

router = APIRouter(prefix="/workers", tags=["Hodimlar"])


class WorkerIn(In):
    filial_id: int
    full_name: Name
    phone: Phone | None = None
    position: StageCode
    hired_at: date | None = None
    model_config = {"json_schema_extra": {"examples": [{
        "filial_id": 1, "full_name": "Gulnora Karimova", "phone": "+998901112233", "position": "tikuv",
        "hired_at": "2026-12-01"}]}}


class WorkerPatch(In):
    filial_id: int | None = None
    full_name: Name | None = None
    phone: Phone | None = None
    position: StageCode | None = None
    is_active: bool | None = None
    hired_at: date | None = None
    fired_at: date | None = None


class WorkerOut(Out):
    id: int
    filial_id: int
    full_name: str
    phone: str | None
    position: StageCode
    is_active: bool
    hired_at: date | None
    fired_at: date | None
    created_at: TkDateTime


def get_worker(db: Session, worker_id: int, lock: bool = False) -> Worker:
    stmt = select(Worker).where(Worker.id == worker_id)
    if lock:
        stmt = stmt.with_for_update()
    w = db.scalar(stmt)
    if w is None:
        raise not_found("Hodim")
    return w


@router.get("", response_model=PageOut[WorkerOut], summary="Hodimlar",
            description="Filtr: filial_id, position, is_active, q (ism/telefon).")
def list_workers(
    pg: Page = Depends(), filial_id: int | None = None, position: StageCode | None = None,
    is_active: bool | None = None, q: str | None = Query(None),
    acc: Access = Depends(access("workers")), db: Session = Depends(get_db),
):
    filial_id = acc.read_filial(filial_id)
    stmt = select(Worker)
    if filial_id is not None:
        stmt = stmt.where(Worker.filial_id == filial_id)
    if position:
        stmt = stmt.where(Worker.position == position)
    if is_active is not None:
        stmt = stmt.where(Worker.is_active == is_active)
    if q:
        stmt = stmt.where(or_(Worker.full_name.contains(q), Worker.phone.contains(q)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Worker.full_name, Worker.id).offset(pg.offset).limit(pg.limit)).all()
    return PageOut(items=[WorkerOut.model_validate(w) for w in rows], total=total)


@router.get("/{worker_id}", response_model=WorkerOut, summary="Hodim")
def read_worker(worker_id: int, acc: Access = Depends(access("workers")), db: Session = Depends(get_db)):
    w = get_worker(db, worker_id)
    acc.check_read(w.filial_id)
    return w


@router.post("", response_model=WorkerOut, status_code=201, summary="Hodim qo'shish",
             description="Hodim ilovaga kirmaydi. position — 8 ta bosqich kodidan biri.")
def create_worker(data: WorkerIn, acc: Access = Depends(access("workers")), db: Session = Depends(get_db)):
    acc.check_write(data.filial_id)
    if db.get(Filial, data.filial_id) is None:
        raise validation("Filial topilmadi", {"field": "filial_id"})
    w = Worker(filial_id=data.filial_id, full_name=data.full_name, phone=clean_phone(data.phone), position=data.position,
               hired_at=data.hired_at or today(), is_active=True, created_by=acc.user.id)
    db.add(w)
    db.flush()
    audit.log(db, acc.user, "create", "worker", w.id,
              f"Hodim qo'shdi: {w.full_name} ({STAGE_NAMES[w.position]})", after=audit.snap(w), filial_id=w.filial_id)
    db.commit()
    return w


@router.patch("/{worker_id}", response_model=WorkerOut, summary="Hodimni tahrirlash, ishdan bo'shatish",
              description="is_active = false — ishdan bo'shatish (fired_at berilmasa bugungi sana). "
                          "Eski hisoblari saqlanadi.")
def patch_worker(worker_id: int, data: WorkerPatch, acc: Access = Depends(access("workers")),
                 db: Session = Depends(get_db)):
    w = get_worker(db, worker_id, lock=True)
    acc.check_write(w.filial_id)
    fields = data.model_dump(exclude_unset=True)
    if "phone" in fields:
        fields["phone"] = clean_phone(fields["phone"])
    for k in ("filial_id", "full_name", "position", "is_active"):
        if k in fields and fields[k] is None:
            raise validation(f"{k} bo'sh bo'lishi mumkin emas", {"field": k})
    if "filial_id" in fields and fields["filial_id"] != w.filial_id:
        acc.check_write(fields["filial_id"])
        if db.get(Filial, fields["filial_id"]) is None:
            raise validation("Filial topilmadi", {"field": "filial_id"})
    before = audit.snap(w)
    for k, v in fields.items():
        setattr(w, k, v)
    if fields.get("is_active") is False and w.fired_at is None:
        w.fired_at = today()
    if fields.get("is_active") is True and "fired_at" not in fields:
        w.fired_at = None
    if w.fired_at and w.hired_at and w.fired_at < w.hired_at:
        raise validation("Ishdan bo'shash sanasi ishga kirgan sanadan oldin bo'lmasin", {"field": "fired_at"})
    fired = before["is_active"] and not w.is_active
    text = f"Hodimni ishdan bo'shatdi: {w.full_name}" if fired else f"Hodimni tahrirladi: {w.full_name}"
    audit.log(db, acc.user, "update", "worker", w.id, text, before=before, after=audit.snap(w), filial_id=w.filial_id)
    db.commit()
    return w
