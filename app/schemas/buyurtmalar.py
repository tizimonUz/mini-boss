from datetime import date, datetime

from pydantic import BaseModel, Field, model_validator

from app.models.enums import BuyurtmaHolat
from app.schemas.base import UtcVaqt, OrmSxema, Sxema


class TarkibQator(Sxema):
    """"Эркак, қора, XL — 200 та"."""

    tur_id: int
    rang_id: int | None = None
    razmer_id: int | None = None
    soni: int = Field(gt=0, le=1_000_000)


def _tarkib_tekshir(tarkib: list[TarkibQator] | None) -> None:
    if not tarkib:
        return
    kalitlar = [(q.tur_id, q.rang_id, q.razmer_id) for q in tarkib]
    if len(kalitlar) != len(set(kalitlar)):
        raise ValueError("Tarkibda bir xil tur/rang/razmer ikki marta yozilgan")


class BuyurtmaCreate(Sxema):
    """Заказ. Tarkib berilsa, reja soni tarkib yig'indisidan olinadi."""

    model_id: int
    mijoz_id: int | None = None
    reja_soni: int | None = Field(default=None, gt=0, le=10_000_000)
    muddat: date | None = None
    izoh: str | None = Field(default=None, max_length=255)
    tarkib: list[TarkibQator] = Field(default_factory=list, max_length=300)

    @model_validator(mode="after")
    def reja(self):
        _tarkib_tekshir(self.tarkib)
        if self.tarkib:
            jami = sum(q.soni for q in self.tarkib)
            if self.reja_soni is not None and self.reja_soni != jami:
                raise ValueError(f"reja_soni ({self.reja_soni}) tarkib yig'indisiga ({jami}) teng emas")
            self.reja_soni = jami
        elif self.reja_soni is None:
            raise ValueError("reja_soni yoki tarkib berilishi shart")
        return self


class BuyurtmaUpdate(Sxema):
    """Tarkib yuborilsa, to'liq almashtiriladi va reja soni qayta hisoblanadi."""

    mijoz_id: int | None = None
    reja_soni: int | None = Field(default=None, gt=0, le=10_000_000)
    muddat: date | None = None
    holat: BuyurtmaHolat | None = None
    izoh: str | None = Field(default=None, max_length=255)
    tarkib: list[TarkibQator] | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def tekshir(self):
        _tarkib_tekshir(self.tarkib)
        return self


class TarkibHolat(BaseModel):
    tur_id: int
    rang_id: int | None
    razmer_id: int | None
    reja: int
    tayyor: int
    foiz: float


class BuyurtmaOut(OrmSxema):
    id: int
    model_id: int
    mijoz_id: int | None
    reja_soni: int
    muddat: date | None
    holat: BuyurtmaHolat
    izoh: str | None
    yaratgan_id: int | None
    yaratilgan: UtcVaqt
    yangilangan: UtcVaqt
    # Hisoblanadigan maydonlar ("Заказ 340/1000, 34%")
    tayyor: int = 0        # yakuniy bo'limdan chiqqani
    foiz: float = 0
    sotilgan: int = 0      # mijozga berilgani
    kechikkan: bool = False


class BuyurtmaToliqOut(BuyurtmaOut):
    tarkib: list[TarkibHolat] = []
