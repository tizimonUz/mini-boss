"""Mato ombori qoldig'i.

Har bir harakatning qoldiqqa ta'siri:  kirim → +miqdor,  bichuvga/brak → −miqdor,  tuzatish → ±miqdor.
Har qanday o'zgarish (yangi, tahrir, o'chirish) qoldiqni manfiyga tushirsa, rad etiladi.
"""
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Mato, MatoHarakati
from app.models.enums import HarakatTuri

NOL = Decimal("0.000")


def tasir(turi: HarakatTuri, miqdor: Decimal) -> Decimal:
    return -miqdor if turi in (HarakatTuri.bichuvga, HarakatTuri.brak) else miqdor


_ishorali = case(
    (MatoHarakati.harakat_turi.in_([HarakatTuri.bichuvga, HarakatTuri.brak]), -MatoHarakati.miqdor),
    else_=MatoHarakati.miqdor,
)


async def mato_qoldigi(db: AsyncSession, mato_id: int) -> Decimal:
    q = await db.scalar(
        select(func.coalesce(func.sum(_ishorali), 0)).where(
            MatoHarakati.mato_id == mato_id, MatoHarakati.ochirilgan.is_(None)
        )
    )
    return Decimal(q)


async def qoldiqni_tekshir(db: AsyncSession, mato_id: int, ozgarish: Decimal) -> Decimal:
    """Mato qatorini qulflaydi (shu mato bo'yicha boshqa amallar kutib turadi) va
    qoldiq + ozgarish >= 0 ekanini tekshiradi. Joriy qoldiqni qaytaradi."""
    await db.execute(select(Mato.id).where(Mato.id == mato_id).with_for_update())
    bor = await mato_qoldigi(db, mato_id)
    if ozgarish < 0 and bor + ozgarish < 0:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Омборда етарли мато йўқ: бор {bor.normalize():f}, керак {(-ozgarish).normalize():f}",
        )
    return bor


async def qoldiq_royxati(db: AsyncSession, faqat_bori: bool = False) -> list[dict]:
    def yigindi(turi: HarakatTuri):
        return func.coalesce(
            func.sum(case((MatoHarakati.harakat_turi == turi, MatoHarakati.miqdor), else_=0)), 0
        )

    rows = await db.execute(
        select(
            Mato.id, Mato.nomi, Mato.olchov, Mato.rang_id,
            yigindi(HarakatTuri.kirim), yigindi(HarakatTuri.bichuvga),
            yigindi(HarakatTuri.brak), yigindi(HarakatTuri.tuzatish),
        )
        .outerjoin(MatoHarakati, (MatoHarakati.mato_id == Mato.id) & MatoHarakati.ochirilgan.is_(None))
        .where(Mato.faol.is_(True))
        .group_by(Mato.id, Mato.nomi, Mato.olchov, Mato.rang_id)
        .order_by(Mato.nomi)
    )
    natija = []
    for mid, nomi, olchov, rang_id, kirim, bichuv, brak, tuzat in rows:
        qoldiq = Decimal(kirim) - Decimal(bichuv) - Decimal(brak) + Decimal(tuzat)
        if faqat_bori and qoldiq <= 0:
            continue
        natija.append({
            "mato_id": mid, "nomi": nomi, "olchov": olchov, "rang_id": rang_id,
            "kirim": kirim, "bichuvga": bichuv, "brak": brak, "tuzatish": tuzat, "qoldiq": qoldiq,
        })
    return natija
