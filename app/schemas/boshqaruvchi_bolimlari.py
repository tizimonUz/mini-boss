from pydantic import Field

from app.schemas.base import OrmSxema, Sxema


class BolimlarBiriktirish(Sxema):
    """Bos adminga bo'limlarni biriktiradi. Ro'yxat to'liq almashtiriladi."""

    bolim_idlar: list[int] = Field(max_length=50)


class BoshqaruvchiBolimOut(OrmSxema):
    boshqaruvchi_id: int
    bolim_id: int
