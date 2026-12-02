"""Tayyor mahsulot ombori.

Qoldiq = yakuniy bosqich bo'limida tikilgani (ish_yozuvlari) − sotilgani (sotuvlar).
O'chirilgan (`ochirilgan` to'ldirilgan) yozuvlar hisobga olinmaydi.

Mahsulot 4 ta belgi bilan aniqlanadi: model + tur + rang + razmer (rang va razmer bo'sh bo'lishi mumkin).
"""
from dataclasses import dataclass

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Bolim, IshYozuvi, Model, Sotuv


@dataclass(frozen=True)
class Mahsulot:
    model_id: int
    tur_id: int
    rang_id: int | None
    razmer_id: int | None


def _shu_mahsulot(jadval, m: Mahsulot):
    # is_not_distinct_from → MySQL'da `<=>`: NULL = NULL ham "teng" hisoblanadi
    return (
        jadval.model_id == m.model_id,
        jadval.tur_id == m.tur_id,
        jadval.rang_id.is_not_distinct_from(m.rang_id),
        jadval.razmer_id.is_not_distinct_from(m.razmer_id),
    )


async def qoldiq(db: AsyncSession, m: Mahsulot, sotuvsiz_id: int | None = None) -> int:
    """Bitta mahsulotning qoldig'i. `sotuvsiz_id`: tahrirlanayotgan sotuvni hisobdan chiqarib turish uchun."""
    kirim = await db.scalar(
        select(func.coalesce(func.sum(IshYozuvi.soni), 0))
        .join(Bolim, Bolim.id == IshYozuvi.bolim_id)
        .where(Bolim.yakuniy_bosqich.is_(True), IshYozuvi.ochirilgan.is_(None), *_shu_mahsulot(IshYozuvi, m))
    )
    q = select(func.coalesce(func.sum(Sotuv.soni), 0)).where(
        Sotuv.ochirilgan.is_(None), *_shu_mahsulot(Sotuv, m)
    )
    if sotuvsiz_id is not None:
        q = q.where(Sotuv.id != sotuvsiz_id)
    sotilgan = await db.scalar(q)
    return int(kirim) - int(sotilgan)


async def qoldiq_royxati(
    db: AsyncSession, model_id: int | None = None, tur_id: int | None = None
) -> list[dict]:
    """Hamma mahsulotlar bo'yicha qoldiq (faqat kirimi yoki sotuvi bor bo'lganlari)."""
    kalit = (IshYozuvi.model_id, IshYozuvi.tur_id, IshYozuvi.rang_id, IshYozuvi.razmer_id)
    q1 = (
        select(*kalit, func.sum(IshYozuvi.soni))
        .join(Bolim, Bolim.id == IshYozuvi.bolim_id)
        .where(Bolim.yakuniy_bosqich.is_(True), IshYozuvi.ochirilgan.is_(None))
        .group_by(*kalit)
    )
    skalit = (Sotuv.model_id, Sotuv.tur_id, Sotuv.rang_id, Sotuv.razmer_id)
    q2 = select(*skalit, func.sum(Sotuv.soni)).where(Sotuv.ochirilgan.is_(None)).group_by(*skalit)
    if model_id is not None:
        q1, q2 = q1.where(IshYozuvi.model_id == model_id), q2.where(Sotuv.model_id == model_id)
    if tur_id is not None:
        q1, q2 = q1.where(IshYozuvi.tur_id == tur_id), q2.where(Sotuv.tur_id == tur_id)

    jami: dict[tuple, list[int]] = {}
    for *k, s in await db.execute(q1):
        jami.setdefault(tuple(k), [0, 0])[0] = int(s)
    for *k, s in await db.execute(q2):
        jami.setdefault(tuple(k), [0, 0])[1] = int(s)

    return [
        {
            "model_id": k[0], "tur_id": k[1], "rang_id": k[2], "razmer_id": k[3],
            "kirim": kirim, "sotilgan": sotilgan, "qoldiq": kirim - sotilgan,
        }
        for k, (kirim, sotilgan) in sorted(jami.items(), key=lambda x: tuple(v or 0 for v in x[0]))
    ]


async def kirimni_kamaytirish_mumkinmi(db: AsyncSession, m: Mahsulot, kamayish: int) -> None:
    """Yakuniy bo'limdagi ish yozuvi o'chirilsa yoki soni kamaytirilsa chaqiriladi.
    Shu mahsulotdan allaqachon sotilgan bo'lsa, ombor manfiyga tushib ketmasligi kerak."""
    if kamayish <= 0:
        return
    await db.execute(select(Model.id).where(Model.id == m.model_id).with_for_update())
    bor = await qoldiq(db, m)
    if bor - kamayish < 0:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Бу маҳсулотдан сотилиб бўлган: омборда {max(bor, 0)} та қолган, {kamayish} та камайтириб бўлмайди",
        )


async def qoldiqni_qulfla_va_tekshir(
    db: AsyncSession, m: Mahsulot, kerak: int, sotuvsiz_id: int | None = None
) -> None:
    """Sotuvdan oldin chaqiriladi. Model qatori FOR UPDATE bilan qulflanadi: shu model bo'yicha boshqa sotuv
    tranzaksiyasi tugaguncha kutib turadi. Shunda ikki sotuvchi bir vaqtda oxirgi mahsulotni sota olmaydi.
    Qulf commit/rollback'da o'zi ochiladi."""
    await db.execute(select(Model.id).where(Model.id == m.model_id).with_for_update())
    bor = await qoldiq(db, m, sotuvsiz_id)
    if kerak > bor:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Омборда етарли эмас: бор {max(bor, 0)} та, сўралди {kerak} та",
        )
