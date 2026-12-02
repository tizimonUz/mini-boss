"""Oylik ("Ойлик" ekrani).

Ruxsatlar (ruxsatlar_fastapi.md 4.4, boshliq → bos, ishchi → tikuvchi; + sotuvchi):
| Amal                                       | bos | tikuvchi, sotuvchi                    | admin |
|--------------------------------------------|-----|---------------------------------------|-------|
| Davrlar ro'yxati                           | ✅  | ✅ faqat sanalar                       | ❌    |
| Davr ochish, yopish, qayta ochish          | ✅  | ❌                                    | ❌    |
| Davr hisoboti (xodimlar ro'yxati, jami)    | ✅  | ✅ faqat o'z qatori                   | ❌    |
| Bonus / jarima / sotuvchi summasi          | ✅  | ❌                                    | ❌    |
| To'lov qilish / o'chirish                  | ✅  | ❌                                    | ❌    |
| To'lovlar ro'yxati                         | ✅  | ✅ faqat o'ziniki                     | ❌    |
| /men/oylik                                 | —   | ✅ o'z hisoblangan, to'langan, qoldiq | —     |

Tikuvchi: ishbay (ish yozuvlaridan avtomatik). Sotuvchi: belgilangan oylik (bos kiritadi, davrga o'zi tushadi).
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Foydalanuvchi, OylikDavri, OylikHisobi, OylikTolovi
from app.models.enums import DavrHolat, HisobTuri, Rol
from app.schemas.oylik_davrlari import DavrCreate, DavrHisobot, DavrOut, DavrQisqaOut
from app.schemas.oylik_hisoblari import HisobUpdate, MeningOyligim, XodimQoshish
from app.schemas.oylik_tolovlari import TolovCreate, TolovOut
from app.services.oylik import NOL, hisob_qatorlari, narxsiz_soni, qayta_hisobla
from app.utils.deps import joriy_foydalanuvchi, rol_kerak
from app.utils.security import hozir

router = APIRouter(prefix="/oylik", tags=["Oylik"])

faqat_bos = rol_kerak(Rol.bos)
# Oylik oluvchilar (tikuvchi, sotuvchi) faqat o'zinikini ko'radi
oylik_koruvchi = rol_kerak(Rol.bos, Rol.tikuvchi, Rol.sotuvchi)
OYLIK_OLUVCHILAR = (Rol.tikuvchi, Rol.sotuvchi)


async def _davr(db: AsyncSession, did: int, qulf: bool = False) -> OylikDavri:
    q = select(OylikDavri).where(OylikDavri.id == did)
    if qulf:
        q = q.with_for_update()
    d = (await db.execute(q)).scalar_one_or_none()
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ойлик даври топилмади")
    return d


# ---------- Davrlar ----------

@router.get("/davrlar", response_model=None, responses={200: {"model": list[DavrOut]}})
async def davrlar(f: Foydalanuvchi = Depends(oylik_koruvchi), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(OylikDavri).order_by(OylikDavri.boshlanish.desc()))).scalars()
    sxema = DavrOut if f.rol == Rol.bos else DavrQisqaOut
    return [sxema.model_validate(d) for d in rows]


@router.post("/davrlar", response_model=DavrOut, status_code=status.HTTP_201_CREATED)
async def davr_ochish(body: DavrCreate, _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    ustma_ust = await db.scalar(
        select(func.count()).where(OylikDavri.boshlanish <= body.tugash, OylikDavri.tugash >= body.boshlanish)
    )
    if ustma_ust:
        raise HTTPException(status.HTTP_409_CONFLICT, "Бу саналар бошқа ойлик даври билан устма-уст тушади")
    d = OylikDavri(boshlanish=body.boshlanish, tugash=body.tugash, holat=DavrHolat.ochiq)
    db.add(d)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Бу саналар бошқа ойлик даври билан устма-уст тушади")
    await db.refresh(d)
    return d


@router.get("/davrlar/{did}", response_model=DavrHisobot)
async def davr_hisoboti(did: int, f: Foydalanuvchi = Depends(oylik_koruvchi), db: AsyncSession = Depends(get_db)):
    """bos: hamma tikuvchilar va jami summalar. tikuvchi: faqat o'z qatori."""
    d = await _davr(db, did)
    if d.holat == DavrHolat.ochiq:
        await qayta_hisobla(db, d)
        await db.commit()
    qatorlar = await hisob_qatorlari(db, d, ishchi_id=None if f.rol == Rol.bos else f.id)
    return DavrHisobot(
        davr=DavrOut.model_validate(d) if f.rol == Rol.bos else DavrQisqaOut.model_validate(d),
        qatorlar=qatorlar,
        jami_hisoblangan=sum((q.hisoblangan for q in qatorlar), NOL),
        jami_tolanadi=sum((q.jami_summa for q in qatorlar), NOL),
        jami_tolangan=sum((q.tolangan for q in qatorlar), NOL),
        jami_qoldiq=sum((q.qoldiq for q in qatorlar), NOL),
        narxsiz_yozuvlar=await narxsiz_soni(db, d) if f.rol == Rol.bos else 0,
    )


@router.put("/davrlar/{did}/yopish", response_model=DavrOut)
async def davr_yopish(
    did: int,
    majburan: bool = Query(default=False, description="Narxsiz (0 so'mli) ish yozuvlari bo'lsa ham yopish"),
    f: Foydalanuvchi = Depends(faqat_bos),
    db: AsyncSession = Depends(get_db),
):
    """Oxirgi marta qayta hisoblaydi va muzlatadi. Shundan keyin bu davrdagi ish yozuvlarini hech kim o'zgartira olmaydi."""
    d = await _davr(db, did, qulf=True)
    if d.holat == DavrHolat.yopiq:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Давр аллақачон ёпилган")
    narxsiz = await narxsiz_soni(db, d)
    if narxsiz and not majburan:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"{narxsiz} та иш ёзувининг ишбай нархи қўйилмаган (0 сўм). Аввал нархни белгиланг",
        )
    await qayta_hisobla(db, d)
    d.holat = DavrHolat.yopiq
    d.yopgan_id = f.id
    d.yopilgan = hozir()
    await db.commit()
    await db.refresh(d)
    return d


@router.put("/davrlar/{did}/ochish", response_model=DavrOut)
async def davr_qayta_ochish(did: int, _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    """Xato topilsa: davr qayta ochiladi, ish yozuvlarini tuzatsa bo'ladi, oylik qayta hisoblanadi."""
    d = await _davr(db, did, qulf=True)
    if d.holat == DavrHolat.ochiq:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Давр аллақачон очиқ")
    d.holat = DavrHolat.ochiq
    d.yopgan_id = None
    d.yopilgan = None
    await db.commit()
    await db.refresh(d)
    return d


# ---------- Bonus va jarima ----------

@router.put("/hisoblar/{hid}", response_model=DavrHisobot)
async def bonus_jarima(
    hid: int,
    body: HisobUpdate,
    f: Foydalanuvchi = Depends(faqat_bos),
    db: AsyncSession = Depends(get_db),
):
    h = await db.get(OylikHisobi, hid)
    if h is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ҳисоб топилмади")
    d = await _davr(db, h.davr_id)
    if d.holat == DavrHolat.yopiq:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Давр ёпилган. Аввал уни қайта очинг")
    data = body.model_dump(exclude_unset=True)
    if "hisoblangan" in data:
        if h.hisob_turi != HisobTuri.belgilangan:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "Тикувчининг ойлиги иш ёзувларидан автоматик ҳисобланади. Бонус ёки жарима қўйинг",
            )
        if data["hisoblangan"] is None:
            data["hisoblangan"] = NOL
    for k in ("bonus", "jarima"):
        if k in data and data[k] is None:
            data[k] = NOL
    for k, v in data.items():
        setattr(h, k, v)
    await db.commit()
    return await davr_hisoboti(d.id, f, db)


@router.post("/davrlar/{did}/xodimlar", response_model=DavrHisobot, status_code=status.HTTP_201_CREATED)
async def davrga_sotuvchi_qoshish(
    did: int,
    body: XodimQoshish,
    f: Foydalanuvchi = Depends(faqat_bos),
    db: AsyncSession = Depends(get_db),
):
    """Sotuvchini davrga qo'lda qo'shish (masalan, belgilangan oyligi kiritilmagan bo'lsa)."""
    d = await _davr(db, did, qulf=True)
    if d.holat == DavrHolat.yopiq:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Давр ёпилган. Аввал уни қайта очинг")
    x = await db.get(Foydalanuvchi, body.ishchi_id)
    if x is None or x.rol != Rol.sotuvchi:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Бундай сотувчи йўқ. Тикувчи иш ёзувлари орқали қўшилади")
    bor = await db.scalar(
        select(OylikHisobi.id).where(OylikHisobi.davr_id == d.id, OylikHisobi.ishchi_id == x.id)
    )
    if bor:
        raise HTTPException(status.HTTP_409_CONFLICT, "Бу сотувчи даврда аллақачон бор. Суммасини ўзгартиринг")
    db.add(OylikHisobi(davr_id=d.id, ishchi_id=x.id, hisob_turi=HisobTuri.belgilangan, jami_soni=0,
                       hisoblangan=body.hisoblangan, bonus=NOL, jarima=NOL, izoh=body.izoh))
    await db.commit()
    return await davr_hisoboti(d.id, f, db)


# ---------- To'lovlar ----------

@router.post("/tolovlar", response_model=TolovOut, status_code=status.HTTP_201_CREATED)
async def tolov(body: TolovCreate, f: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    """"Тўланди". Yopiq davrga ham to'lov qilsa bo'ladi (odatda oylik davr yopilgach beriladi)."""
    await _davr(db, body.davr_id)
    x = await db.get(Foydalanuvchi, body.ishchi_id)
    if x is None or x.rol not in OYLIK_OLUVCHILAR:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Бундай тикувчи ёки сотувчи йўқ")
    t = OylikTolovi(**body.model_dump(), tolagan_id=f.id, tolangan_vaqt=hozir())
    db.add(t)
    await db.commit()
    await db.refresh(t)
    return t


@router.get("/tolovlar", response_model=list[TolovOut])
async def tolovlar(
    davr_id: int | None = None,
    ishchi_id: int | None = None,
    f: Foydalanuvchi = Depends(oylik_koruvchi),
    db: AsyncSession = Depends(get_db),
):
    q = select(OylikTolovi).order_by(OylikTolovi.tolangan_vaqt.desc())
    if f.rol != Rol.bos:
        q = q.where(OylikTolovi.ishchi_id == f.id)  # faqat o'ziniki
    elif ishchi_id:
        q = q.where(OylikTolovi.ishchi_id == ishchi_id)
    if davr_id:
        q = q.where(OylikTolovi.davr_id == davr_id)
    return (await db.execute(q)).scalars().all()


@router.delete("/tolovlar/{tid}", status_code=status.HTTP_204_NO_CONTENT)
async def tolovni_ochirish(tid: int, _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    """Xato kiritilgan to'lovni o'chirish."""
    t = await db.get(OylikTolovi, tid)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Тўлов топилмади")
    await db.delete(t)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- Tikuvchi: o'z oyligi ----------

men_router = APIRouter(tags=["Oylik"])


@men_router.get("/men/oylik", response_model=list[MeningOyligim])
async def mening_oyligim(f: Foydalanuvchi = Depends(joriy_foydalanuvchi), db: AsyncSession = Depends(get_db)):
    """Har bir davr bo'yicha: necha dona tikdim, qancha hisoblandi, qancha oldim, qancha qoldi."""
    davrlar_ = (await db.execute(select(OylikDavri).order_by(OylikDavri.boshlanish.desc()).limit(12))).scalars().all()
    natija = []
    for d in davrlar_:
        if d.holat == DavrHolat.ochiq:
            await qayta_hisobla(db, d)
        qator = await hisob_qatorlari(db, d, ishchi_id=f.id)
        if not qator:
            continue
        q = qator[0]
        natija.append(
            MeningOyligim(
                davr_id=d.id, boshlanish=d.boshlanish, tugash=d.tugash, holat=d.holat,
                jami_soni=q.jami_soni, hisoblangan=q.hisoblangan, bonus=q.bonus, jarima=q.jarima,
                jami_summa=q.jami_summa, tolangan=q.tolangan, qoldiq=q.qoldiq,
            )
        )
    await db.commit()
    return natija
