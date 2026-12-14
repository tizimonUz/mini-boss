"""Markaziy bank (cbu.uz) USD kursi va so'mga o'girish."""
import logging
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.orm import Session

from app.config import now, settings
from app.errors import AppError, validation
from app.models import CurrencyRate

log = logging.getLogger("tikuv.currency")


class CbuError(Exception):
    pass


def fetch_cbu(d: date | None = None) -> tuple[date, Decimal]:
    """Markaziy bankdan USD kursini oladi. d=None — bugungi. Qaytaradi: (kurs sanasi, kurs)."""
    url = settings.cbu_url_today if d is None else settings.cbu_url_date.format(date=d.isoformat())
    try:
        r = httpx.get(url, timeout=settings.cbu_timeout, follow_redirects=True)
        r.raise_for_status()
        data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise CbuError(str(e)) from e
    if not isinstance(data, list):
        raise CbuError("Kutilmagan javob formati")
    for item in data:
        if isinstance(item, dict) and item.get("Ccy") == "USD":
            try:
                rate = Decimal(str(item["Rate"])).quantize(Decimal("0.01"), ROUND_HALF_UP)
                rate_date = datetime.strptime(item["Date"], "%d.%m.%Y").date()
            except (KeyError, ValueError, ArithmeticError) as e:
                raise CbuError(f"USD qatori noto'g'ri: {e}") from e
            if rate <= 0:
                raise CbuError("Kurs musbat emas")
            return rate_date, rate
    raise CbuError("Javobda USD yo'q")


def save_rate(db: Session, d: date, rate: Decimal, source: str) -> None:
    stmt = insert(CurrencyRate).values(date=d, usd_uzs=rate, source=source, fetched_at=now(),
                                       created_at=now(), updated_at=now())
    stmt = stmt.on_duplicate_key_update(usd_uzs=stmt.inserted.usd_uzs, source=stmt.inserted.source,
                                        fetched_at=stmt.inserted.fetched_at, updated_at=stmt.inserted.updated_at)
    db.execute(stmt)


def fetch_and_store_today(db: Session) -> tuple[date, Decimal]:
    rate_date, rate = fetch_cbu(None)
    save_rate(db, rate_date, rate, "cbu")
    db.commit()
    return rate_date, rate


@dataclass
class RateInfo:
    rate: Decimal
    is_fallback: bool
    rate_date: date


def get_rate(db: Session, d: date) -> RateInfo:
    """Yozuv sanasi uchun kurs.

    1) bazada aynan shu sana bo'lsa — o'sha;
    2) bo'lmasa Markaziy bank arxividan olinadi (dam olish kunida u oldingi ish kuni kursini beradi)
       va shu sana uchun ham saqlanadi;
    3) Markaziy bank ishlamasa — shu sanadan oldingi eng yaqin ma'lum kurs, rate_is_fallback = true;
    4) umuman kurs bo'lmasa — 409.
    """
    row = db.get(CurrencyRate, d)
    if row is not None:
        return RateInfo(row.usd_uzs, False, d)
    try:
        rate_date, rate = fetch_cbu(d)
        if rate_date > d:  # arxiv kelajakdagi kursni qaytarmasligi kerak
            raise CbuError("Arxiv boshqa sana kursini qaytardi")
        save_rate(db, rate_date, rate, "cbu")
        if rate_date != d:
            save_rate(db, d, rate, f"cbu:{rate_date.isoformat()}")
        return RateInfo(rate, False, rate_date)
    except CbuError as e:
        log.warning("CBU ishlamadi (%s): %s", d, e)
    prev = db.scalar(select(CurrencyRate).where(CurrencyRate.date <= d).order_by(CurrencyRate.date.desc()).limit(1))
    if prev is None:
        prev = db.scalar(select(CurrencyRate).order_by(CurrencyRate.date.desc()).limit(1))
    if prev is None:
        raise AppError(409, "RATE_UNAVAILABLE",
                       "Dollar kursi topilmadi: Markaziy bank javob bermayapti. Keyinroq urinib ko'ring "
                       "yoki summani so'mda kiriting")
    return RateInfo(prev.usd_uzs, True, prev.date)


def round_som(x: Decimal) -> int:
    """0,5 yuqoriga yaxlitlanadi."""
    return int(x.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def check_amount(amount: Decimal, currency: str, field: str = "amount") -> None:
    if currency not in ("UZS", "USD"):
        raise validation(f"{field}: valyuta UZS yoki USD bo'lishi kerak", {"field": "currency"})
    if currency == "UZS" and amount != amount.to_integral_value():
        raise validation(f"{field}: so'm butun son bo'lishi kerak", {"field": field})
    if amount.as_tuple().exponent < -2:  # type: ignore[operator]
        raise validation(f"{field}: dollar 2 xonali kasrgacha", {"field": field})


@dataclass
class Converted:
    rate: Decimal | None
    is_fallback: bool
    uzs: int


def to_uzs(db: Session, amount: Decimal, currency: str, d: date, multiplier: Decimal = Decimal(1)) -> Converted:
    """amount × multiplier ni so'mga o'giradi. So'mda bo'lsa rate = None."""
    check_amount(amount, currency)
    if currency == "UZS":
        return Converted(None, False, round_som(amount * multiplier))
    info = get_rate(db, d)
    return Converted(info.rate, info.is_fallback, round_som(amount * multiplier * info.rate))
