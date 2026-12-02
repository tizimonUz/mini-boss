from datetime import date, datetime
from decimal import Decimal

from pydantic import Field

from app.schemas.base import UtcVaqt, OrmSxema, Sxema


class IshbayNarxCreate(Sxema):
    """Bos: "Тикув бўлимида Футболка (эркак) — 1 донаси 3 000 сўм, 1-декабрдан".
    `amal_boshi` berilmasa, bugundan boshlab."""

    model_id: int
    tur_id: int
    bolim_id: int
    narx: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    amal_boshi: date | None = None


class IshbayNarxUpdate(Sxema):
    narx: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    amal_oxiri: date | None = None


class IshbayNarxOut(OrmSxema):
    id: int
    model_id: int
    tur_id: int
    bolim_id: int
    narx: Decimal
    amal_boshi: date
    amal_oxiri: date | None
    yaratgan_id: int | None
    yaratilgan: UtcVaqt


class IshbayNarxNatija(IshbayNarxOut):
    """Yangi narx qo'shilganda: narxi hali qo'yilmagan (0 so'm) eski ish yozuvlaridan nechtasi yangilandi."""

    yangilangan_yozuvlar: int = 0
