from datetime import datetime

from pydantic import Field

from app.schemas.base import UtcVaqt, OrmSxema, Sxema


class BolimCreate(Sxema):
    nomi: str = Field(min_length=1, max_length=50)
    tartib: int = Field(default=0, ge=0, le=1000)
    yakuniy_bosqich: bool = False


class BolimUpdate(Sxema):
    """Faqat yuborilgan maydonlar o'zgaradi."""

    nomi: str | None = Field(default=None, min_length=1, max_length=50)
    tartib: int | None = Field(default=None, ge=0, le=1000)
    yakuniy_bosqich: bool | None = None
    faol: bool | None = None


class BolimOut(OrmSxema):
    id: int
    nomi: str
    tartib: int
    yakuniy_bosqich: bool
    faol: bool
    yaratilgan: UtcVaqt
    yangilangan: UtcVaqt
