from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from app.models.enums import DavrHolat
from app.schemas.base import Sxema


class HisobUpdate(Sxema):
    """Bos: bonus yoki jarima qo'yish (faqat ochiq davrda).
    `hisoblangan`ni faqat sotuvchi (belgilangan) qatorida o'zgartirsa bo'ladi, tikuvchiniki ish yozuvlaridan hisoblanadi."""

    hisoblangan: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    bonus: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    jarima: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    izoh: str | None = Field(default=None, max_length=255)


class XodimQoshish(Sxema):
    """Davrga sotuvchini qo'lda qo'shish (belgilangan oyligi kiritilmagan bo'lsa yoki boshqa summa kerak bo'lsa)."""

    ishchi_id: int
    hisoblangan: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    izoh: str | None = Field(default=None, max_length=255)


class MeningOyligim(BaseModel):
    """Tikuvchi va sotuvchi: o'z hisoblangan, to'langan va qoldiq summasi (GET /men/oylik)."""

    davr_id: int
    boshlanish: date
    tugash: date
    holat: DavrHolat
    jami_soni: int
    hisoblangan: Decimal
    bonus: Decimal
    jarima: Decimal
    jami_summa: Decimal
    tolangan: Decimal
    qoldiq: Decimal
