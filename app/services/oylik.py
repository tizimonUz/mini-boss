"""Oylik hisoblash.

- Davr ochiq bo'lsa: har ko'rilganda ish yozuvlaridan qayta hisoblanadi (bonus/jarima saqlanib qoladi).
- Davr yopiq bo'lsa: hisob muzlatiladi, shu davrga tushadigan ish yozuvlarini hech kim o'zgartira olmaydi.
"""
from datetime import date
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Foydalanuvchi, IshYozuvi, OylikDavri, OylikHisobi, OylikTolovi
from app.models.enums import DavrHolat, HisobTuri, Rol
from app.schemas.oylik_davrlari import HisobQator

NOL = Decimal("0.00")


async def sana_davri(db: AsyncSession, sana: date) -> OylikDavri | None:
    return (
        await db.execute(select(OylikDavri).where(OylikDavri.boshlanish <= sana, OylikDavri.tugash >= sana))
    ).scalar_one_or_none()


async def yopiq_davr_tekshir(db: AsyncSession, sana: date) -> None:
    """Ish yozuvini qo'shish/o'zgartirish/o'chirishdan oldin chaqiriladi."""
    d = await sana_davri(db, sana)
    if d is not None and d.holat == DavrHolat.yopiq:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"{sana:%d.%m.%Y} санаси ёпилган ойлик даврига тушади. Аввал бос даврни қайта очиши керак",
        )


def yopiq_davrda_emas(sana_ustuni):
    """SQL sharti: shu sana yopiq davrga tushmaydi (ommaviy UPDATE'larda ishlatiladi)."""
    return ~exists().where(
        OylikDavri.holat == DavrHolat.yopiq,
        OylikDavri.boshlanish <= sana_ustuni,
        OylikDavri.tugash >= sana_ustuni,
    )


def _davr_yozuvlari(davr: OylikDavri):
    return (
        IshYozuvi.sana >= davr.boshlanish,
        IshYozuvi.sana <= davr.tugash,
        IshYozuvi.ochirilgan.is_(None),
    )


async def narxsiz_soni(db: AsyncSession, davr: OylikDavri) -> int:
    return int(await db.scalar(select(func.count()).where(*_davr_yozuvlari(davr), IshYozuvi.narx == 0)) or 0)


async def qayta_hisobla(db: AsyncSession, davr: OylikDavri) -> None:
    """Ochiq davr uchun oylik_hisoblari jadvalini ish yozuvlaridan yangilaydi. Commit qilmaydi."""
    if davr.holat != DavrHolat.ochiq:
        return
    # Davr qatorini qulflash: bir vaqtda ikki so'rov qayta hisoblasa, qatorlar ikki marta yaratilmaydi
    await db.execute(select(OylikDavri.id).where(OylikDavri.id == davr.id).with_for_update())

    yigindi = {
        ishchi: (int(soni), summa or NOL)
        for ishchi, soni, summa in await db.execute(
            select(IshYozuvi.ishchi_id, func.sum(IshYozuvi.soni), func.sum(IshYozuvi.summa))
            .where(*_davr_yozuvlari(davr))
            .group_by(IshYozuvi.ishchi_id)
        )
    }
    tolov_olganlar = set(
        (await db.execute(select(OylikTolovi.ishchi_id).where(OylikTolovi.davr_id == davr.id).distinct())).scalars()
    )
    mavjud = {
        h.ishchi_id: h
        for h in (await db.execute(select(OylikHisobi).where(OylikHisobi.davr_id == davr.id))).scalars()
    }
    # Belgilangan oylikli faol sotuvchilar: davrga avtomatik qo'shiladi
    sotuvchilar = {
        fid: summa
        for fid, summa in await db.execute(
            select(Foydalanuvchi.id, Foydalanuvchi.belgilangan_oylik).where(
                Foydalanuvchi.rol == Rol.sotuvchi,
                Foydalanuvchi.faol.is_(True),
                Foydalanuvchi.belgilangan_oylik.is_not(None),
            )
        )
    }
    sotuvchi_idlar = set(
        (await db.execute(
            select(Foydalanuvchi.id).where(
                Foydalanuvchi.rol == Rol.sotuvchi, Foydalanuvchi.id.in_(tolov_olganlar | set(sotuvchilar))
            )
        )).scalars()
    )

    for xodim in set(yigindi) | tolov_olganlar | set(mavjud) | set(sotuvchilar):
        h = mavjud.get(xodim)
        if h is not None and h.hisob_turi == HisobTuri.belgilangan:
            continue  # bos belgilagan/qo'lda o'zgartirgan summa: qayta hisoblashda tegilmaydi
        if h is None and xodim in sotuvchi_idlar:
            db.add(OylikHisobi(davr_id=davr.id, ishchi_id=xodim, hisob_turi=HisobTuri.belgilangan,
                               jami_soni=0, hisoblangan=sotuvchilar.get(xodim) or NOL, bonus=NOL, jarima=NOL))
            continue
        soni, summa = yigindi.get(xodim, (0, NOL))
        if h is None:
            db.add(OylikHisobi(davr_id=davr.id, ishchi_id=xodim, hisob_turi=HisobTuri.ishbay,
                               jami_soni=soni, hisoblangan=summa, bonus=NOL, jarima=NOL))
        elif h.jami_soni != soni or h.hisoblangan != summa:
            h.jami_soni, h.hisoblangan = soni, summa
    await db.flush()


async def hisob_qatorlari(db: AsyncSession, davr: OylikDavri, ishchi_id: int | None = None) -> list[HisobQator]:
    tolangan = (
        select(OylikTolovi.ishchi_id, func.sum(OylikTolovi.summa).label("jami"))
        .where(OylikTolovi.davr_id == davr.id)
        .group_by(OylikTolovi.ishchi_id)
        .subquery()
    )
    q = (
        select(OylikHisobi, Foydalanuvchi.fio, Foydalanuvchi.bolim_id, tolangan.c.jami)
        .join(Foydalanuvchi, Foydalanuvchi.id == OylikHisobi.ishchi_id)
        .outerjoin(tolangan, tolangan.c.ishchi_id == OylikHisobi.ishchi_id)
        .where(OylikHisobi.davr_id == davr.id)
        .order_by(Foydalanuvchi.fio)
    )
    if ishchi_id is not None:
        q = q.where(OylikHisobi.ishchi_id == ishchi_id)

    qatorlar = []
    for h, fio, bolim_id, tol in await db.execute(q):
        # Bazadagi GENERATED ustun eski bo'lishi mumkin (flush'dan keyin qayta o'qilmagan), shuning uchun shu yerda hisoblaymiz
        jami = h.hisoblangan + h.bonus - h.jarima
        tol = tol or NOL
        qatorlar.append(
            HisobQator(
                hisob_id=h.id, ishchi_id=h.ishchi_id, fio=fio, bolim_id=bolim_id, hisob_turi=h.hisob_turi,
                jami_soni=h.jami_soni, hisoblangan=h.hisoblangan, bonus=h.bonus, jarima=h.jarima,
                jami_summa=jami, tolangan=tol, qoldiq=jami - tol, izoh=h.izoh,
            )
        )
    return qatorlar
