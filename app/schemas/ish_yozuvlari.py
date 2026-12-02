"""Ish yozuvlari sxemalari.

Klient `narx`, `summa`, `yozgan_id` yubora olmaydi (extra="forbid": yuborsa 422).
Javob ikki xil: `IshYozuviOut` (narxsiz: boshqaruvchi) va `IshYozuviBosOut` (narx bilan: bos va admin).
"""
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.base import UtcVaqt, OrmSxema, Sxema


class IshYozuviCreate(Sxema):
    """"Иш ёзиш" oynasi: kim, qaysi bo'limda, qaysi mahsulotdan, nechta."""

    uuid: UUID | None = None  # offline uchun: ilova o'zi yaratadi
    ishchi_id: int
    bolim_id: int
    buyurtma_id: int | None = None  # qaysi buyurtma uchun (ixtiyoriy)
    model_id: int
    tur_id: int
    rang_id: int | None = None
    razmer_id: int | None = None
    soni: int = Field(gt=0, le=100_000)
    izoh: str | None = Field(default=None, max_length=255)
    sana: date | None = None  # admin uchun faqat bugun; bos o'tgan sanani ham yoza oladi


class IshYozuviUpdate(Sxema):
    """Mahsulot va bo'lim o'zgarmaydi: xato bo'lsa, yozuv o'chirilib qaytadan yoziladi."""

    ishchi_id: int | None = None
    soni: int | None = Field(default=None, gt=0, le=100_000)
    izoh: str | None = Field(default=None, max_length=255)


class IshYozuviOut(OrmSxema):
    id: int
    uuid: str
    sana: date
    ishchi_id: int
    bolim_id: int
    buyurtma_id: int | None
    model_id: int
    tur_id: int
    rang_id: int | None
    razmer_id: int | None
    soni: int
    yozgan_id: int
    izoh: str | None
    yaratilgan: UtcVaqt
    yangilangan: UtcVaqt


class IshYozuviBosOut(IshYozuviOut):
    narx: Decimal
    summa: Decimal


class BugungiYozganlarim(BaseModel):
    """"Бугун ёзганларим: 6 ёзув · 180 дона"."""

    sana: date
    yozuvlar_soni: int
    jami_dona: int
    yozuvlar: list[IshYozuviOut]


class YozuvchiKunlik(BaseModel):
    """Admin/bos: kim (qaysi boshqaruvchi) shu kuni qancha ish yozdi. Hech narsa yozmagan faol boshqaruvchilar ham chiqadi (0)."""

    yozgan_id: int
    fio: str
    rol: str
    yozuvlar_soni: int
    jami_dona: int
    jami_summa: Decimal


class IshchiDona(BaseModel):
    ishchi_id: int
    fio: str
    dona: int


class BolimBugun(BaseModel):
    """"Тикув бўлими: 150 дона · 5 та ишчи"."""

    bolim_id: int
    nomi: str
    sana: date
    jami_dona: int
    ishchilar_soni: int
    ishchilar: list[IshchiDona]
