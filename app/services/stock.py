"""Tayyor mahsulot qoldig'i: har bir o'zgarish qatorni qulflab, jurnal bilan bitta tranzaksiyada.

Joylar: "filial" — filial ombori (F<filial>); "seller" — omborchi sotuvchiga bergan, hali sotilmagan mahsulot
(S<filial>U<sotuvchi>; filial — mahsulot qaysi filial omboridan chiqqani).
"""
from datetime import date

from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import Session

from app.config import now
from app.errors import insufficient
from app.models import StockBalance, StockMove, User


def loc_key(location: str, filial_id: int, seller_id: int | None = None) -> str:
    if location == "seller":
        return f"S{filial_id}U{seller_id}"
    return f"F{filial_id}"


def lock_balance(db: Session, location: str, filial_id: int, model_id: int,
                 seller_id: int | None = None) -> StockBalance:
    # Avvalgi o'zgarishlar bazaga yozilsin: aks holda qayta o'qish (populate_existing) ularni bosib ketadi.
    db.flush()
    key = loc_key(location, filial_id, seller_id)
    t = now()
    stmt = insert(StockBalance).values(location=location, filial_id=filial_id, seller_id=seller_id,
                                       loc_key=key, model_id=model_id, qty=0, created_at=t, updated_at=t)
    db.execute(stmt.on_duplicate_key_update(id=StockBalance.__table__.c.id))
    return db.scalar(select(StockBalance).where(StockBalance.loc_key == key, StockBalance.model_id == model_id)
                     .with_for_update().execution_options(populate_existing=True))


def move(db: Session, user: User | None, location: str, filial_id: int, model_id: int, delta: int,
         reason: str, ref_id: int | None, d: date, seller_id: int | None = None,
         to_seller: int | None = None) -> StockBalance:
    """seller_id — sotuvchidagi qoldiq; to_seller — filial harakati jurnalida kimga berilgani/kimdan qaytgani."""
    bal = lock_balance(db, location, filial_id, model_id, seller_id)
    if bal.qty + delta < 0:
        raise insufficient(bal.qty, -delta, "dona")
    bal.qty += delta
    db.add(StockMove(location=location, filial_id=filial_id, seller_id=seller_id or to_seller, model_id=model_id,
                     qty_delta=delta, reason=reason, ref_id=ref_id, date=d, created_by=user.id if user else None))
    return bal
