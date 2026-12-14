from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import today
from app.currency import get_rate
from app.db import get_db
from app.deps import current_user
from app.errors import AppError, validation
from app.models import Filial, User
from app.schemas import MoneyOut, Out

router = APIRouter(tags=["Umumiy"])


class FilialOut(Out):
    id: int
    name: str
    is_main: bool


class RateOut(Out):
    date: date
    usd_uzs: MoneyOut
    rate_date: date
    is_fallback: bool


@router.get("/filials", response_model=list[FilialOut], summary="Filiallar")
def filials(_: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Filial).order_by(Filial.id)).all()


@router.get("/currency-rates", response_model=RateOut,
            summary="Shu sana kursi; bazada bo'lmasa Markaziy bankdan oladi",
            description="Dam olish kuni uchun oldingi ish kuni kursi qaytadi. Markaziy bank ishlamasa — oxirgi "
                        "ma'lum kurs va is_fallback = true.")
def currency_rate(d: date | None = Query(None, alias="date"), _: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    d = d or today()
    if d > today():
        raise validation("Kelajakdagi sana uchun kurs yo'q", {"field": "date"})
    info = get_rate(db, d)
    db.commit()
    return RateOut(date=d, usd_uzs=info.rate, rate_date=info.rate_date, is_fallback=info.is_fallback)


@router.get("/health", summary="Server holati (bazaga ulanishni tekshiradi)")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except Exception as e:  # noqa: BLE001
        raise AppError(503, "DB_UNAVAILABLE", "Baza bilan aloqa yo'q") from e
    return {"status": "ok", "db": "ok"}
