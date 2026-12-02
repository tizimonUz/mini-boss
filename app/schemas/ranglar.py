from datetime import datetime
from typing import Annotated

from pydantic import Field, StringConstraints

from app.schemas.base import UtcVaqt, OrmSxema, Sxema

HexKod = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]


class RangCreate(Sxema):
    nomi: str = Field(min_length=1, max_length=50)
    hex_kod: HexKod | None = None


class RangUpdate(Sxema):
    nomi: str | None = Field(default=None, min_length=1, max_length=50)
    hex_kod: HexKod | None = None
    faol: bool | None = None


class RangOut(OrmSxema):
    id: int
    nomi: str
    hex_kod: str | None
    faol: bool
    yangilangan: UtcVaqt
