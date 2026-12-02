"""Fon vazifasi: eskirgan ma'lumotlarni vaqti-vaqti bilan tozalash (server ishlab turganda o'zi bajariladi).

- Muddati o'tgan yoki bekor qilingan login sessiyalari (SESSIYA_SAQLASH_KUN kundan eski) o'chiriladi:
  har bir kirishda yangi sessiya yaratiladi, tozalanmasa jadval cheksiz o'sadi.
- Login rate-limit xotirasidagi eski IP yozuvlari olib tashlanadi.
Audit jurnali TOZALANMAYDI: u doimiy saqlanadi.
"""
import asyncio
import logging
from datetime import timedelta

from sqlalchemy import delete, or_

from app.database import SessionLocal
from app.database.config import settings
from app.models import KirishSessiyasi
from app.utils.deps import kirish_limiti
from app.utils.security import hozir

log = logging.getLogger("mini_boss")

ORALIQ_SOAT = 6
BIRINCHI_KUTISH_SONIYA = 60


async def bir_marta_tozala() -> int:
    chegara = hozir() - timedelta(days=settings.SESSIYA_SAQLASH_KUN)
    async with SessionLocal() as db:
        natija = await db.execute(
            delete(KirishSessiyasi).where(
                or_(KirishSessiyasi.tugash_vaqti < chegara, KirishSessiyasi.bekor_qilingan < chegara)
            )
        )
        await db.commit()
    kirish_limiti.tozala()
    return natija.rowcount


async def tozalovchi() -> None:
    await asyncio.sleep(BIRINCHI_KUTISH_SONIYA)
    while True:
        try:
            n = await bir_marta_tozala()
            if n:
                log.info("Eskirgan sessiyalar o'chirildi: %d ta", n)
        except Exception:
            log.exception("Tozalash vazifasida xato (keyingi safar qayta urinadi)")
        await asyncio.sleep(ORALIQ_SOAT * 3600)
