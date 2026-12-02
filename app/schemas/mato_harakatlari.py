"""Mato ombori harakatlari ("Мато келди", "Брак ёзиш", "Бичувга бериш", inventarizatsiya)."""
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import Field

from app.models.enums import HarakatTuri
from app.schemas.base import UtcVaqt, OrmSxema, Sxema

Miqdor = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=3)]


class MatoKirim(Sxema):
    """"Мато келди": Қайси мато · Неча кг · 1 кг нархи → жами (server hisoblaydi)."""

    uuid: UUID | None = None
    mato_id: int
    miqdor: Miqdor
    narx: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    yetkazuvchi_id: int | None = None
    buyurtma_id: int | None = None
    izoh: str | None = Field(default=None, max_length=255)
    sana: date | None = None  # admin uchun faqat bugun


class MatoChiqim(Sxema):
    """"Бичувга бериш" yoki "Брак ёзиш". Ombordagi qoldiqdan ko'p bo'lsa → 400."""

    uuid: UUID | None = None
    mato_id: int
    miqdor: Miqdor
    buyurtma_id: int | None = None  # qaysi buyurtma uchun bichilyapti
    izoh: str | None = Field(default=None, max_length=255)
    sana: date | None = None


class MatoTuzatish(Sxema):
    """Inventarizatsiya (faqat bos): sanab chiqilgan haqiqiy qoldiq. Farqni server o'zi hisoblaydi."""

    mato_id: int
    haqiqiy_qoldiq: Decimal = Field(ge=0, max_digits=12, decimal_places=3)
    izoh: str = Field(min_length=3, max_length=255)  # sababi majburiy


class HarakatUpdate(Sxema):
    miqdor: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=3)
    narx: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)  # faqat kirimda
    yetkazuvchi_id: int | None = None                                                 # faqat kirimda
    izoh: str | None = Field(default=None, max_length=255)


class HarakatOut(OrmSxema):
    id: int
    uuid: str
    mato_id: int
    harakat_turi: HarakatTuri
    miqdor: Decimal
    narx: Decimal | None
    jami_summa: Decimal | None
    yetkazuvchi_id: int | None
    buyurtma_id: int | None
    sana: date
    yaratgan_id: int
    izoh: str | None
    yaratilgan: UtcVaqt
    yangilangan: UtcVaqt
