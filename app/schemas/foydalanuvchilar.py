"""Foydalanuvchi sxemalari. `parol_hash` hech qaysi javob sxemasida YO'Q, bu ataylab qilingan."""
from datetime import date, datetime
from decimal import Decimal

from typing import Annotated

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.models.enums import Rol
from app.schemas.base import UtcVaqt, OrmSxema, Parol, RasmliSxema, Sxema, Telefon
from app.utils.security import bugun

# Ism/familiya: ixtiyoriy, bo'sh qoldirish yoki null yuborib tozalash mumkin
IsmMaydon = Field(default=None, min_length=1, max_length=50)

# Qo'shimcha telefon: xorijiy raqam ham bo'lishi mumkin, shuning uchun +998 majburiy emas
QoshimchaTelefon = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9]{7,15}$")]


class ShaxsiyMalumot(Sxema):
    """Ixtiyoriy shaxsiy maydonlar: xodimning o'zi ham, bos ham o'zgartiradi. null → tozalanadi."""

    ism: str | None = IsmMaydon
    familiya: str | None = IsmMaydon
    tugilgan_sana: date | None = None
    manzil: str | None = Field(default=None, min_length=1, max_length=255)
    qoshimcha_telefon: QoshimchaTelefon | None = None

    @field_validator("tugilgan_sana")
    @classmethod
    def sana_mantiqiy(cls, v: date | None):
        if v is not None and not (date(1920, 1, 1) <= v <= bugun()):
            raise ValueError("Tug'ilgan sana noto'g'ri")
        return v


# ---------- So'rovlar (klient → server) ----------

class FoydalanuvchiCreate(ShaxsiyMalumot):
    """Bos yangi xodim qo'shadi. Tikuvchi ilovaga kirmaydi: telefoni ixtiyoriy, paroli berilmaydi."""

    fio: str = Field(min_length=3, max_length=100)
    telefon: Telefon | None = None
    parol: Parol | None = None
    rol: Rol
    bolim_id: int | None = None
    belgilangan_oylik: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)

    @model_validator(mode="after")
    def tikuvchida_bolim_bolsin(self):
        if self.rol == Rol.tikuvchi and self.bolim_id is None:
            raise ValueError("Tikuvchi uchun bo'lim tanlanishi shart")
        if self.rol == Rol.tikuvchi and self.parol is not None:
            raise ValueError("Tikuvchi ilovaga kirmaydi: unga parol berilmaydi")
        if self.rol != Rol.tikuvchi and (self.telefon is None or self.parol is None):
            raise ValueError("Ilovaga kiradigan xodim uchun telefon va parol shart")
        if self.belgilangan_oylik is not None and self.rol != Rol.sotuvchi:
            raise ValueError("Belgilangan oylik faqat sotuvchiga qo'yiladi (tikuvchi ishbay oladi)")
        return self


class FoydalanuvchiUpdate(ShaxsiyMalumot):
    """Bos foydalanuvchini tahrirlaydi. Parol bu yerda o'zgarmaydi, uning alohida endpointi bor."""

    fio: str | None = Field(default=None, min_length=3, max_length=100)
    telefon: Telefon | None = None
    rol: Rol | None = None
    bolim_id: int | None = None
    belgilangan_oylik: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)


class ProfilOzgartirish(ShaxsiyMalumot):
    """Xodim o'z profilini o'zgartiradi. Telefon (login), rol, bo'lim, oylik bu yerda YO'Q: ularni faqat bos o'zgartiradi."""

    fio: str | None = Field(default=None, min_length=3, max_length=100)


class ParolOzgartirish(Sxema):
    """Foydalanuvchi o'z parolini o'zgartiradi: eski parol shart."""

    eski_parol: str = Field(min_length=1, max_length=128)
    yangi_parol: Parol

    @model_validator(mode="after")
    def bir_xil_bolmasin(self):
        if self.eski_parol == self.yangi_parol:
            raise ValueError("Yangi parol eskisidan farq qilishi kerak")
        return self


class ParolTiklash(Sxema):
    """Bos boshqa foydalanuvchining parolini tiklaydi."""

    yangi_parol: Parol


# ---------- Javoblar (server → klient) ----------

class FoydalanuvchiOut(RasmliSxema):
    """Bos va foydalanuvchining o'zi ko'radigan to'liq profil (rasm_url, rasm_kichik_url bilan)."""

    id: int
    fio: str
    ism: str | None
    familiya: str | None
    tugilgan_sana: date | None
    manzil: str | None
    qoshimcha_telefon: str | None
    telefon: str | None  # tikuvchida bo'lmasligi mumkin
    rol: Rol
    bolim_id: int | None
    belgilangan_oylik: Decimal | None
    faol: bool
    oxirgi_kirish: UtcVaqt | None
    yaratilgan: UtcVaqt
    yangilangan: UtcVaqt


class FoydalanuvchiQisqaOut(RasmliSxema):
    """Admin o'z bo'limidagi tikuvchilarni shu ko'rinishda ko'radi (telefon ham ko'rinmaydi)."""

    id: int
    fio: str
    bolim_id: int | None
