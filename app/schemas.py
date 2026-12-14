"""Umumiy sxema turlari."""
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, StringConstraints

from app.config import TASHKENT


def _dt(v: datetime) -> str:
    return (v if v.tzinfo else v.replace(tzinfo=TASHKENT)).isoformat()


TkDateTime = Annotated[datetime, PlainSerializer(_dt, return_type=str, when_used="json")]

StageCode = Literal["bichuv", "overlok", "tikuv", "raspa", "chistka", "piston", "dazmol", "upakovka"]
RoleCode = Literal["boss", "head_manager", "assistant_manager", "storekeeper", "seller"]
Currency = Literal["UZS", "USD"]

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=50)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, max_length=30, pattern=r"^\+?[0-9 ()-]{5,30}$")]
Kg = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=3)]
Money = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
Som = Annotated[int, Field(ge=0, le=10**13)]
PosSom = Annotated[int, Field(gt=0, le=10**13)]
Qty = Annotated[int, Field(gt=0, le=1_000_000)]
Month = Annotated[str, StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]

# Maydon nomi "date" bo'lganda annotatsiya uchun (date: Day | None = None).
Day = date

T = TypeVar("T")


class In(BaseModel):
    """Kiruvchi so'rovlar: noma'lum maydonlar rad etiladi."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PageOut(BaseModel, Generic[T]):
    items: list[T]
    total: int


class Ok(BaseModel):
    ok: bool = True


def _q(places: str):
    return lambda v: str(Decimal(v).quantize(Decimal(places)))


# Chiquvchi sonlar doim bir xil formatda: kg — 3 xona, dollar/kurs — 2 xona (JSON'da satr).
KgOut = Annotated[Decimal, PlainSerializer(_q("0.001"), return_type=str, when_used="json")]
MoneyOut = Annotated[Decimal, PlainSerializer(_q("0.01"), return_type=str, when_used="json")]
