from datetime import datetime
from decimal import Decimal

from pydantic import Field

from app.models.enums import TolovTuri, TolovUsuli
from app.schemas.base import UtcVaqt, OrmSxema, Sxema


class TolovCreate(Sxema):
    """"Тўланди" tugmasi. `tolagan_id` va vaqtni server qo'yadi."""

    davr_id: int
    ishchi_id: int
    summa: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    tolov_turi: TolovTuri
    usul: TolovUsuli = TolovUsuli.naqd
    izoh: str | None = Field(default=None, max_length=255)


class TolovOut(OrmSxema):
    id: int
    davr_id: int
    ishchi_id: int
    summa: Decimal
    tolov_turi: TolovTuri
    usul: TolovUsuli
    tolangan_vaqt: UtcVaqt
    tolagan_id: int
    izoh: str | None
