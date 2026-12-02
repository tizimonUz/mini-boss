"""Buyurtma bajarilishi va bog'lanish tekshiruvlari.

Tayyor = buyurtmaga bog'langan, yakuniy bosqich bo'limidagi (Қадоқлаш) ish yozuvlari yig'indisi.
"""
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Bolim, Buyurtma, BuyurtmaTarkibi, IshYozuvi, Sotuv
from app.models.enums import BuyurtmaHolat
from app.schemas.buyurtmalar import BuyurtmaOut, BuyurtmaToliqOut, TarkibHolat
from app.utils.security import bugun


async def buyurtma_tekshir(
    db: AsyncSession, buyurtma_id: int | None, model_id: int | None = None, tugaganga_ruxsat: bool = False
) -> Buyurtma | None:
    """Ish yozuvi, sotuv yoki mato harakatini buyurtmaga bog'lashdan oldin.
    Bekor qilingan (va odatda tugagan) buyurtmaga bog'lab bo'lmaydi; model mos kelishi shart."""
    if buyurtma_id is None:
        return None
    b = await db.get(Buyurtma, buyurtma_id)
    if b is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Бундай буюртма йўқ")
    yopiq = {BuyurtmaHolat.bekor} if tugaganga_ruxsat else {BuyurtmaHolat.bekor, BuyurtmaHolat.tugadi}
    if b.holat in yopiq:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Бу буюртма ёпилган (тугаган ёки бекор қилинган)")
    if model_id is not None and b.model_id != model_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Маҳсулот модели буюртмадаги моделга мос эмас")
    return b


def _foiz(tayyor: int, reja: int) -> float:
    return round(min(tayyor / reja * 100, 100.0), 1) if reja else 0.0


async def _yigindilar(db: AsyncSession, idlar: list[int]) -> tuple[dict[int, int], dict[int, int]]:
    if not idlar:
        return {}, {}
    tayyor = dict(
        (await db.execute(
            select(IshYozuvi.buyurtma_id, func.sum(IshYozuvi.soni))
            .join(Bolim, Bolim.id == IshYozuvi.bolim_id)
            .where(IshYozuvi.buyurtma_id.in_(idlar), Bolim.yakuniy_bosqich.is_(True), IshYozuvi.ochirilgan.is_(None))
            .group_by(IshYozuvi.buyurtma_id)
        )).all()
    )
    sotilgan = dict(
        (await db.execute(
            select(Sotuv.buyurtma_id, func.sum(Sotuv.soni))
            .where(Sotuv.buyurtma_id.in_(idlar), Sotuv.ochirilgan.is_(None))
            .group_by(Sotuv.buyurtma_id)
        )).all()
    )
    return {k: int(v) for k, v in tayyor.items()}, {k: int(v) for k, v in sotilgan.items()}


def _kechikkanmi(b: Buyurtma) -> bool:
    return bool(b.muddat and b.muddat < bugun() and b.holat not in (BuyurtmaHolat.tugadi, BuyurtmaHolat.bekor))


async def royxat_chiqar(db: AsyncSession, buyurtmalar: list[Buyurtma]) -> list[BuyurtmaOut]:
    tayyor, sotilgan = await _yigindilar(db, [b.id for b in buyurtmalar])
    natija = []
    for b in buyurtmalar:
        t = tayyor.get(b.id, 0)
        natija.append(BuyurtmaOut.model_validate(b).model_copy(update={
            "tayyor": t, "foiz": _foiz(t, b.reja_soni), "sotilgan": sotilgan.get(b.id, 0), "kechikkan": _kechikkanmi(b),
        }))
    return natija


async def toliq_chiqar(db: AsyncSession, b: Buyurtma) -> BuyurtmaToliqOut:
    (asosiy,) = await royxat_chiqar(db, [b])
    tarkib = (await db.execute(
        select(BuyurtmaTarkibi).where(BuyurtmaTarkibi.buyurtma_id == b.id).order_by(BuyurtmaTarkibi.id)
    )).scalars().all()
    tayyor_qator = {
        (tur, rang, razmer): int(s)
        for tur, rang, razmer, s in await db.execute(
            select(IshYozuvi.tur_id, IshYozuvi.rang_id, IshYozuvi.razmer_id, func.sum(IshYozuvi.soni))
            .join(Bolim, Bolim.id == IshYozuvi.bolim_id)
            .where(IshYozuvi.buyurtma_id == b.id, Bolim.yakuniy_bosqich.is_(True), IshYozuvi.ochirilgan.is_(None))
            .group_by(IshYozuvi.tur_id, IshYozuvi.rang_id, IshYozuvi.razmer_id)
        )
    }
    return BuyurtmaToliqOut(
        **asosiy.model_dump(),
        tarkib=[
            TarkibHolat(
                tur_id=q.tur_id, rang_id=q.rang_id, razmer_id=q.razmer_id, reja=q.soni,
                tayyor=(t := tayyor_qator.get((q.tur_id, q.rang_id, q.razmer_id), 0)), foiz=_foiz(t, q.soni),
            )
            for q in tarkib
        ],
    )
