"""Hisobot va bosh sahifa (panel) javoblari."""
from datetime import date
from decimal import Decimal

from pydantic import BaseModel

from app.schemas.buyurtmalar import BuyurtmaOut


class BolimDona(BaseModel):
    """"Бичув 220" — bo'lim bo'yicha bir kunlik ish."""

    bolim_id: int
    nomi: str
    dona: int
    ishchilar_soni: int
    summa: Decimal | None = None  # faqat bos uchun (ishbay haq)


class SotuvQisqa(BaseModel):
    sotuvlar_soni: int   # nechta sotuv yozuvi
    dona: int            # jami necha dona berildi
    summa: Decimal | None = None  # faqat bos uchun


class BosPanel(BaseModel):
    """5-ekran: Бошлиқ бош саҳифа."""

    sana: date
    bolimlar: list[BolimDona]
    jami_dona: int
    buyurtmalar: list[BuyurtmaOut]     # faol buyurtmalar, bajarilish foizi bilan
    kechikkan_buyurtmalar: int
    sotuv: SotuvQisqa                  # "Сотувга 90"
    tayyor_mahsulot_omborda: int       # tayyor mahsulot qoldig'i (jami dona)
    narxsiz_ish_yozuvlari: int         # ishbay narxi qo'yilmagan yozuvlar (oylikdan oldin tuzatish kerak)


class AdminPanel(BaseModel):
    """2-ekran: Бошқарувчи бош саҳифа."""

    sana: date
    yozuvlar_soni: int                 # "Бугун ёзганларим: 6 ёзув"
    jami_dona: int                     # "· 180 дона"
    bolimlar: list[BolimDona]          # o'z bo'limlari bugun


class SotuvchiPanel(BaseModel):
    sana: date
    sotuv: SotuvQisqa                  # bugun o'zi bergani (narxsiz)


class IshchiQator(BaseModel):
    ishchi_id: int
    fio: str
    bolim_id: int | None
    dona: int
    summa: Decimal | None = None


class KunlikBolim(BaseModel):
    sana: date
    bolim_id: int
    nomi: str
    dona: int


class IshlabChiqarishHisobot(BaseModel):
    dan: date
    gacha: date
    jami_dona: int
    jami_summa: Decimal | None = None
    bolimlar: list[BolimDona]
    ishchilar: list[IshchiQator]
    kunlik: list[KunlikBolim]


class SotuvGuruh(BaseModel):
    id: int | None
    nomi: str
    sotuvlar_soni: int
    dona: int
    summa: Decimal


class SotuvKunlik(BaseModel):
    sana: date
    sotuvlar_soni: int
    dona: int
    summa: Decimal


class SotuvHisobot(BaseModel):
    dan: date
    gacha: date
    jami_dona: int
    jami_summa: Decimal
    narxsiz_sotuvlar: int    # bos hali narx qo'ymagan sotuvlar (summaga kirmagan)
    kunlik: list[SotuvKunlik]
    mijozlar: list[SotuvGuruh]
    modellar: list[SotuvGuruh]


class MatoQator(BaseModel):
    mato_id: int
    nomi: str
    olchov: str
    kirim: Decimal
    kirim_summa: Decimal
    bichuvga: Decimal
    brak: Decimal
    tuzatish: Decimal
    hozirgi_qoldiq: Decimal


class MatoHisobot(BaseModel):
    dan: date
    gacha: date
    jami_kirim_summa: Decimal
    matolar: list[MatoQator]
