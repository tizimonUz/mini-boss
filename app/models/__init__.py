"""Barcha modellar shu yerda import qilinadi, shunda Alembic ularni ko'radi."""
from app.models.audit_jurnali import AuditJurnali
from app.models.bolimlar import Bolim
from app.models.buyurtma_tarkibi import BuyurtmaTarkibi
from app.models.buyurtmalar import Buyurtma
from app.models.boshqaruvchi_bolimlari import BoshqaruvchiBolim
from app.models.foydalanuvchilar import Foydalanuvchi
from app.models.ish_yozuvlari import IshYozuvi
from app.models.ishbay_narxlar import IshbayNarx
from app.models.kirish_sessiyalari import KirishSessiyasi
from app.models.mahsulot_turlari import MahsulotTuri
from app.models.mato_harakatlari import MatoHarakati
from app.models.matolar import Mato
from app.models.mijozlar import Mijoz
from app.models.modellar import Model
from app.models.oylik_davrlari import OylikDavri
from app.models.oylik_hisoblari import OylikHisobi
from app.models.oylik_tolovlari import OylikTolovi
from app.models.ranglar import Rang
from app.models.razmerlar import Razmer
from app.models.sotuvlar import Sotuv
from app.models.yetkazib_beruvchilar import YetkazibBeruvchi

__all__ = [
    "AuditJurnali",
    "Bolim",
    "Buyurtma",
    "BuyurtmaTarkibi",
    "BoshqaruvchiBolim",
    "Foydalanuvchi",
    "IshYozuvi",
    "IshbayNarx",
    "KirishSessiyasi",
    "MahsulotTuri",
    "Mato",
    "MatoHarakati",
    "Mijoz",
    "Model",
    "OylikDavri",
    "OylikHisobi",
    "OylikTolovi",
    "Rang",
    "Razmer",
    "Sotuv",
    "YetkazibBeruvchi",
]
