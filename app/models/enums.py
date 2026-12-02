"""Bazadagi ENUM ustunlar uchun qiymatlar. Pydantic sxemalarda ham shular ishlatiladi."""
from enum import StrEnum

from sqlalchemy import Enum as SAEnum


class Rol(StrEnum):
    """Lavozimlar (2026-12-02 dagi tuzilma)."""

    bos = "bos"                    # sex egasi: hamma narsa, analitika, pul
    admin = "admin"                # asosiy ish boshqaruvchi: hamma bo'limlar, boshqaruvchilar ishini kuzatadi
                                   # va tuzatadi, ish narx/summalarini ko'radi
    boshqaruvchi = "boshqaruvchi"  # oddiy boshqaruvchi: o'ziga biriktirilgan bo'limlarga ish yozadi
    sotuvchi = "sotuvchi"          # sotuv: mijozlar, tayyor mahsulot
    tikuvchi = "tikuvchi"          # ilovaga KIRMAYDI: faqat xodim sifatida (ish yoziladi, oylik hisoblanadi)


# Ilovaga kira oladigan rollar
KIRADIGAN_ROLLAR = frozenset({Rol.bos, Rol.admin, Rol.boshqaruvchi, Rol.sotuvchi})
# Ishlab chiqarishni to'liq ko'radigan va tuzatadiganlar (bo'lim cheklovi yo'q, ish narxlari ko'rinadi)
NAZORATCHILAR = frozenset({Rol.bos, Rol.admin})


class DavrHolat(StrEnum):
    ochiq = "ochiq"   # ish yozuvlari qo'shiladi/tuzatiladi, oylik har safar qayta hisoblanadi
    yopiq = "yopiq"   # hisob muzlatilgan: shu davrdagi ish yozuvlarini hech kim (bos ham) o'zgartira olmaydi


class HisobTuri(StrEnum):
    ishbay = "ishbay"            # tikuvchi: ish yozuvlaridan avtomatik (dona × narx)
    belgilangan = "belgilangan"  # sotuvchi: bos belgilagan summa (qo'lda o'zgartirsa bo'ladi)


class TolovTuri(StrEnum):
    avans = "avans"
    oylik = "oylik"


class TolovUsuli(StrEnum):
    naqd = "naqd"
    karta = "karta"


class Olchov(StrEnum):
    kg = "kg"
    metr = "metr"


class HarakatTuri(StrEnum):
    kirim = "kirim"          # mato keldi (+)
    bichuvga = "bichuvga"    # bichuv bo'limiga berildi (−)
    brak = "brak"            # yaroqsiz (−)
    tuzatish = "tuzatish"    # inventarizatsiya: haqiqiy qoldiqqa tenglashtirish (+ yoki −), faqat bos


class BuyurtmaHolat(StrEnum):
    yangi = "yangi"            # qabul qilindi, hali boshlanmagan
    jarayonda = "jarayonda"    # birinchi ish yozuvi tushganda avtomatik
    tugadi = "tugadi"
    bekor = "bekor"


class AuditAmal(StrEnum):
    qoshish = "qoshish"
    ozgartirish = "ozgartirish"
    ochirish = "ochirish"
    kirish = "kirish"
    kirish_xato = "kirish_xato"   # noto'g'ri parol / bloklangan hisob (xavfsizlik uchun)
    chiqish = "chiqish"
    eksport = "eksport"           # Excel yuklab olish
    tolov = "tolov"


def db_enum(enum_cls: type[StrEnum]) -> SAEnum:
    """MySQL ENUM: bazaga Python nomi emas, qiymati ('bos') yoziladi."""
    return SAEnum(
        enum_cls,
        values_callable=lambda e: [m.value for m in e],
        native_enum=True,
        validate_strings=True,
    )
