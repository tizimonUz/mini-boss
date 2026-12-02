"""Sotuv sxemalari.

Ikki xil javob bor: `SotuvOut` (narxsiz, sotuvchi va admin uchun) va `SotuvBosOut` (narx bilan, faqat bos).
Shunday qilinsa, sotuvchiga narx tasodifan ham ko'rinib qolmaydi.
"""
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import Field

from app.schemas.base import UtcVaqt, OrmSxema, Sxema


class SotuvCreate(Sxema):
    """Sotuv oynasi: qaysi mahsulot, nechta, kimga, izoh.
    `bergan_id` va `sana`ni server o'zi qo'yadi (sanani faqat bos o'zgartira oladi)."""

    uuid: UUID | None = None   # offline uchun: ilova o'zi yaratadi
    model_id: int
    tur_id: int
    rang_id: int | None = None
    razmer_id: int | None = None
    soni: int = Field(gt=0, le=100_000)
    mijoz_id: int | None = None
    # Offline'da yangi qo'shilgan mijoz: ilova uning server id'sini hali bilmaydi, o'zi yaratgan uuid'ni yuboradi
    mijoz_uuid: UUID | None = None
    buyurtma_id: int | None = None  # tayyor buyurtmani mijozga berish
    izoh: str | None = Field(default=None, max_length=255)

    # Faqat bos uchun. Boshqalar yuborsa rad etiladi
    narx: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    sana: date | None = None


class SotuvUpdate(Sxema):
    """Faqat yuborilgan maydonlar o'zgaradi. Mahsulot (model/tur/rang/razmer) o'zgarmaydi:
    xato bo'lsa, sotuv o'chirilib qaytadan yoziladi."""

    soni: int | None = Field(default=None, gt=0, le=100_000)
    mijoz_id: int | None = None
    izoh: str | None = Field(default=None, max_length=255)
    narx: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)  # faqat bos


class SotuvOut(OrmSxema):
    id: int
    uuid: str
    sana: date
    model_id: int
    tur_id: int
    rang_id: int | None
    razmer_id: int | None
    soni: int
    mijoz_id: int | None
    buyurtma_id: int | None
    bergan_id: int
    izoh: str | None
    yaratilgan: UtcVaqt
    yangilangan: UtcVaqt


class SotuvBosOut(SotuvOut):
    narx: Decimal | None
    jami_summa: Decimal | None


class QoldiqOut(Sxema):
    """Omborda tayyor mahsulot: "Омборда: 60 та"."""

    model_id: int
    tur_id: int
    rang_id: int | None
    razmer_id: int | None
    kirim: int       # yakuniy bo'limda tikilgani
    sotilgan: int
    qoldiq: int
