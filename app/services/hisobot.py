"""Hisobotlar uchun so'rovlar. JSON javob ham, Excel ham shu funksiyalardan foydalanadi.

`ruxsat`: None = cheklovsiz (bos, admin), set = faqat shu bo'limlar (boshqaruvchi).
`pul`: False bo'lsa summalar hisoblanmaydi va qaytarilmaydi (boshqaruvchi narx/summa ko'rmaydi).
"""
from datetime import date
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import case, distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Bolim, Foydalanuvchi, IshYozuvi, Mato, MatoHarakati, Mijoz, Model, Sotuv
from app.models.enums import HarakatTuri

NOL = Decimal("0")


def davr_tekshir(dan: date, gacha: date) -> None:
    if gacha < dan:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "«гача» санаси «дан»дан олдин бўлиши мумкин эмас")
    if (gacha - dan).days > 366:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ҳисобот даври 1 йилдан ошмасин")


def _ish_shart(dan: date, gacha: date, ruxsat: set[int] | None):
    shart = [IshYozuvi.sana >= dan, IshYozuvi.sana <= gacha, IshYozuvi.ochirilgan.is_(None)]
    if ruxsat is not None:
        shart.append(IshYozuvi.bolim_id.in_(ruxsat or {-1}))
    return shart


async def bolimlar_boyicha(
    db: AsyncSession, dan: date, gacha: date, ruxsat: set[int] | None = None, pul: bool = False
) -> list[dict]:
    """Hamma faol bo'limlar (ishi bo'lmasa ham 0 bilan), tartib bo'yicha."""
    yig = (
        select(
            IshYozuvi.bolim_id.label("bid"),
            func.sum(IshYozuvi.soni).label("dona"),
            func.count(distinct(IshYozuvi.ishchi_id)).label("ishchilar"),
            func.sum(IshYozuvi.summa).label("summa"),
        )
        .where(*_ish_shart(dan, gacha, ruxsat))
        .group_by(IshYozuvi.bolim_id)
        .subquery()
    )
    q = (
        select(Bolim.id, Bolim.nomi, yig.c.dona, yig.c.ishchilar, yig.c.summa)
        .outerjoin(yig, yig.c.bid == Bolim.id)
        .where(Bolim.faol.is_(True))
        .order_by(Bolim.tartib, Bolim.id)
    )
    if ruxsat is not None:
        q = q.where(Bolim.id.in_(ruxsat or {-1}))
    return [
        {"bolim_id": i, "nomi": n, "dona": int(d or 0), "ishchilar_soni": int(k or 0),
         "summa": (s or NOL) if pul else None}
        for i, n, d, k, s in await db.execute(q)
    ]


async def ishlab_chiqarish(db: AsyncSession, dan: date, gacha: date, ruxsat: set[int] | None, pul: bool) -> dict:
    bolimlar = await bolimlar_boyicha(db, dan, gacha, ruxsat, pul)
    ishchilar = [
        {"ishchi_id": i, "fio": fio, "bolim_id": b, "dona": int(d), "summa": (s or NOL) if pul else None}
        for i, fio, b, d, s in await db.execute(
            select(Foydalanuvchi.id, Foydalanuvchi.fio, Foydalanuvchi.bolim_id,
                   func.sum(IshYozuvi.soni), func.sum(IshYozuvi.summa))
            .join(Foydalanuvchi, Foydalanuvchi.id == IshYozuvi.ishchi_id)
            .where(*_ish_shart(dan, gacha, ruxsat))
            .group_by(Foydalanuvchi.id, Foydalanuvchi.fio, Foydalanuvchi.bolim_id)
            .order_by(func.sum(IshYozuvi.soni).desc())
        )
    ]
    kunlik = [
        {"sana": s, "bolim_id": b, "nomi": n, "dona": int(d)}
        for s, b, n, d in await db.execute(
            select(IshYozuvi.sana, Bolim.id, Bolim.nomi, func.sum(IshYozuvi.soni))
            .join(Bolim, Bolim.id == IshYozuvi.bolim_id)
            .where(*_ish_shart(dan, gacha, ruxsat))
            .group_by(IshYozuvi.sana, Bolim.id, Bolim.nomi, Bolim.tartib)
            .order_by(IshYozuvi.sana, Bolim.tartib)
        )
    ]
    return {
        "dan": dan, "gacha": gacha, "jami_dona": sum(b["dona"] for b in bolimlar),
        "jami_summa": sum((b["summa"] for b in bolimlar), NOL) if pul else None,
        "bolimlar": bolimlar, "ishchilar": ishchilar, "kunlik": kunlik,
    }


def _sotuv_shart(dan: date, gacha: date, bergan_id: int | None = None):
    shart = [Sotuv.sana >= dan, Sotuv.sana <= gacha, Sotuv.ochirilgan.is_(None)]
    if bergan_id is not None:
        shart.append(Sotuv.bergan_id == bergan_id)
    return shart


async def sotuv_qisqa(db: AsyncSession, dan: date, gacha: date, bergan_id: int | None = None, pul: bool = False) -> dict:
    n, d, s = (await db.execute(
        select(func.count(Sotuv.id), func.coalesce(func.sum(Sotuv.soni), 0), func.coalesce(func.sum(Sotuv.jami_summa), 0))
        .where(*_sotuv_shart(dan, gacha, bergan_id))
    )).one()
    return {"sotuvlar_soni": int(n), "dona": int(d), "summa": Decimal(s) if pul else None}


async def sotuv_hisoboti(db: AsyncSession, dan: date, gacha: date) -> dict:
    shart = _sotuv_shart(dan, gacha)
    ustunlar = (func.count(Sotuv.id), func.sum(Sotuv.soni), func.coalesce(func.sum(Sotuv.jami_summa), 0))

    def guruh(rows):
        return [{"id": i, "nomi": n or "— (мижозсиз)", "sotuvlar_soni": int(k), "dona": int(d), "summa": Decimal(s)}
                for i, n, k, d, s in rows]

    kunlik = [
        {"sana": sana, "sotuvlar_soni": int(k), "dona": int(d), "summa": Decimal(s)}
        for sana, k, d, s in await db.execute(select(Sotuv.sana, *ustunlar).where(*shart).group_by(Sotuv.sana).order_by(Sotuv.sana))
    ]
    mijozlar = guruh(await db.execute(
        select(Mijoz.id, Mijoz.nomi, *ustunlar).select_from(Sotuv).outerjoin(Mijoz, Mijoz.id == Sotuv.mijoz_id)
        .where(*shart).group_by(Mijoz.id, Mijoz.nomi).order_by(func.sum(Sotuv.soni).desc())
    ))
    modellar = guruh(await db.execute(
        select(Model.id, Model.nomi, *ustunlar).select_from(Sotuv).join(Model, Model.id == Sotuv.model_id)
        .where(*shart).group_by(Model.id, Model.nomi).order_by(func.sum(Sotuv.soni).desc())
    ))
    narxsiz = await db.scalar(select(func.count()).where(*shart, Sotuv.narx.is_(None)))
    return {
        "dan": dan, "gacha": gacha,
        "jami_dona": sum(k["dona"] for k in kunlik), "jami_summa": sum((k["summa"] for k in kunlik), NOL),
        "narxsiz_sotuvlar": int(narxsiz or 0), "kunlik": kunlik, "mijozlar": mijozlar, "modellar": modellar,
    }


async def mato_hisoboti(db: AsyncSession, dan: date, gacha: date) -> dict:
    def yig(turi: HarakatTuri, ustun=None, davrda: bool = True):
        shart = MatoHarakati.harakat_turi == turi
        if davrda:
            shart = shart & (MatoHarakati.sana >= dan) & (MatoHarakati.sana <= gacha)
        return func.coalesce(func.sum(case((shart, ustun if ustun is not None else MatoHarakati.miqdor), else_=0)), 0)

    ishorali = case(
        (MatoHarakati.harakat_turi.in_([HarakatTuri.bichuvga, HarakatTuri.brak]), -MatoHarakati.miqdor),
        else_=MatoHarakati.miqdor,
    )
    rows = await db.execute(
        select(
            Mato.id, Mato.nomi, Mato.olchov,
            yig(HarakatTuri.kirim), yig(HarakatTuri.kirim, MatoHarakati.jami_summa),
            yig(HarakatTuri.bichuvga), yig(HarakatTuri.brak), yig(HarakatTuri.tuzatish),
            func.coalesce(func.sum(ishorali), 0),
        )
        .outerjoin(MatoHarakati, (MatoHarakati.mato_id == Mato.id) & MatoHarakati.ochirilgan.is_(None))
        .where(Mato.faol.is_(True))
        .group_by(Mato.id, Mato.nomi, Mato.olchov)
        .order_by(Mato.nomi)
    )
    matolar = [
        {"mato_id": i, "nomi": n, "olchov": o.value, "kirim": Decimal(k), "kirim_summa": Decimal(ks),
         "bichuvga": Decimal(b), "brak": Decimal(br), "tuzatish": Decimal(t), "hozirgi_qoldiq": Decimal(q)}
        for i, n, o, k, ks, b, br, t, q in rows
    ]
    return {"dan": dan, "gacha": gacha, "jami_kirim_summa": sum((m["kirim_summa"] for m in matolar), NOL), "matolar": matolar}
