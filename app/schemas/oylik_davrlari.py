from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, model_validator

from app.models.enums import DavrHolat, HisobTuri
from app.schemas.base import UtcVaqt, OrmSxema, Sxema


class DavrCreate(Sxema):
    """"16–30 ноябрь" kabi davr ochish."""

    boshlanish: date
    tugash: date

    @model_validator(mode="after")
    def tartib(self):
        if self.tugash < self.boshlanish:
            raise ValueError("Tugash sanasi boshlanishdan oldin bo'lishi mumkin emas")
        if (self.tugash - self.boshlanish).days > 62:
            raise ValueError("Davr 2 oydan uzun bo'lmasin")
        return self


class DavrQisqaOut(OrmSxema):
    """Tikuvchi faqat sanalar va holatni ko'radi."""

    id: int
    boshlanish: date
    tugash: date
    holat: DavrHolat


class DavrOut(DavrQisqaOut):
    yopgan_id: int | None
    yopilgan: UtcVaqt | None
    yaratilgan: UtcVaqt


class HisobQator(BaseModel):
    """Oylik jadvalidagi bitta qator (bitta tikuvchi)."""

    hisob_id: int
    ishchi_id: int
    fio: str
    bolim_id: int | None
    hisob_turi: HisobTuri   # ishbay (tikuvchi) yoki belgilangan (sotuvchi)
    jami_soni: int          # davrda tikkan dona (sotuvchida 0)
    hisoblangan: Decimal    # ishbay bo'yicha
    bonus: Decimal
    jarima: Decimal
    jami_summa: Decimal     # hisoblangan + bonus − jarima
    tolangan: Decimal       # avans + oylik to'lovlari
    qoldiq: Decimal         # hali berilishi kerak
    izoh: str | None


class DavrHisobot(BaseModel):
    """Ойлик ekrani: "Жами тўланади 1 140 000" va ishchilar ro'yxati."""

    davr: DavrOut | DavrQisqaOut
    qatorlar: list[HisobQator]
    jami_hisoblangan: Decimal
    jami_tolanadi: Decimal
    jami_tolangan: Decimal
    jami_qoldiq: Decimal
    narxsiz_yozuvlar: int   # ishbay narxi qo'yilmagan (0 so'mli) ish yozuvlari soni: yopishdan oldin tuzatish kerak
