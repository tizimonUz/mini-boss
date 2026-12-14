"""Tayyor mahsulot qoldig'i: har bir o'zgarish qatorni qulflab, jurnal bilan bitta tranzaksiyada."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import Session

from app.config import now
from app.errors import insufficient
from app.models import StockBalance, StockMove, User


def loc_key(location: str, filial_id: int) -> str:
    """Filial ombori: F<id>. Sotuvchi zaxirasi qaysi filialdan kelgani bo'yicha: S<id>."""
    return f"{'F' if location == 'filial' else 'S'}{filial_id}"


def lock_balance(db: Session, location: str, filial_id: int, model_id: int) -> StockBalance:
    # Avvalgi o'zgarishlar bazaga yozilsin: aks holda qayta o'qish (populate_existing) ularni bosib ketadi.
    db.flush()
    key = loc_key(location, filial_id)
    t = now()
    stmt = insert(StockBalance).values(location=location, filial_id=filial_id,
                                       loc_key=key, model_id=model_id, qty=0, created_at=t, updated_at=t)
    db.execute(stmt.on_duplicate_key_update(id=StockBalance.__table__.c.id))
    return db.scalar(select(StockBalance).where(StockBalance.loc_key == key, StockBalance.model_id == model_id)
                     .with_for_update().execution_options(populate_existing=True))


def move(db: Session, user: User | None, location: str, filial_id: int, model_id: int, delta: int,
         reason: str, ref_id: int | None, d: date) -> StockBalance:
    bal = lock_balance(db, location, filial_id, model_id)
    if bal.qty + delta < 0:
        raise insufficient(bal.qty, -delta, "dona")
    bal.qty += delta
    db.add(StockMove(location=location, filial_id=filial_id, model_id=model_id,
                     qty_delta=delta, reason=reason, ref_id=ref_id, date=d, created_by=user.id if user else None))
    return bal
