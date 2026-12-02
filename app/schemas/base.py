"""Barcha sxemalar uchun umumiy sozlamalar va turlar."""
from datetime import UTC, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, StringConstraints, computed_field


class Sxema(BaseModel):
    """Klientdan keladigan ma'lumotlar uchun: bo'sh joylar kesiladi, ortiqcha maydon qabul qilinmaydi."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class OrmSxema(BaseModel):
    """Javoblar uchun: SQLAlchemy obyektidan to'g'ridan-to'g'ri o'qiladi."""

    model_config = ConfigDict(from_attributes=True)


class RasmliSxema(OrmSxema):
    """Rasmi bor obyektlar (model, mato). Bazadagi ichki kalit (`rasm`) javobga chiqmaydi, o'rniga URL'lar beriladi.
    Rasmni olish uchun ham Authorization sarlavhasi kerak (Flutter: Image.network(url, headers: {...}))."""

    rasm: str | None = Field(default=None, exclude=True)

    @computed_field
    @property
    def rasm_url(self) -> str | None:
        return f"/rasmlar/{self.rasm}.webp" if self.rasm else None

    @computed_field
    @property
    def rasm_kichik_url(self) -> str | None:
        """Ro'yxatlar uchun kichik nusxa (400px): internet sekin bo'lsa ham tez ochiladi."""
        return f"/rasmlar/{self.rasm}_kichik.webp" if self.rasm else None


def _utc_matn(v: datetime) -> str:
    if v.tzinfo is not None:
        v = v.astimezone(UTC)
    return v.replace(tzinfo=None).isoformat() + "Z"


# Javobdagi barcha vaqtlar UTC va oxirida "Z" bilan: "2026-12-02T03:15:46Z".
# "Z"siz bo'lsa Dart DateTime.parse() uni mahalliy vaqt deb tushunib, 5 soat xato qilardi.
UtcVaqt = Annotated[datetime, PlainSerializer(_utc_matn, return_type=str, when_used="json")]

# Login = telefon raqami, faqat +998XXXXXXXXX ko'rinishida
Telefon = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\+998[0-9]{9}$")]

# Parol: kamida 8 belgi. Yuqori chegara juda uzun parol bilan serverni qiynashdan himoya qiladi
Parol = Annotated[str, StringConstraints(min_length=8, max_length=128)]
