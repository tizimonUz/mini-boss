"""Sotuv oynasi ("Сотувга бериш"): mijozlar, sotuvlar, tayyor mahsulot qoldig'i.

Ruxsatlar (ruxsatlar_fastapi.md 4.6). "admin / sotuvchi" ustuni = admin, boshqaruvchi va sotuvchi:
| Amal                                   | bos            | admin / sotuvchi                           | tikuvchi |
|----------------------------------------|----------------|--------------------------------------------|----------|
| Tayyor mahsulot qoldig'ini ko'rish     | ✅             | ✅                                         | ❌       |
| Mijozlar ro'yxati, yangi mijoz qo'shish| ✅             | ✅                                         | ❌       |
| Mijozni tahrirlash / o'chirish         | ✅             | ❌                                         | ❌       |
| Sotuv qo'shish                         | ✅ (narx bilan)| ✅ (narxsiz)                               | ❌       |
| Sotuvlarni ko'rish                     | ✅ hammasi     | faqat o'zi bergani, narx/summa ko'rinmaydi | ❌       |
| Sotuvni tahrirlash / o'chirish         | ✅             | faqat o'zinikini va faqat bugungisini      | ❌       |

Qoida: sotilayotgan son ombordagi qoldiqdan ko'p bo'lsa → 400 "Омборда етарли эмас".
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Foydalanuvchi, MahsulotTuri, Mijoz, Model, Rang, Razmer, Sotuv
from app.models.enums import Rol
from app.schemas.mijozlar import MijozCreate, MijozOut, MijozUpdate
from app.schemas.sotuvlar import QoldiqOut, SotuvBosOut, SotuvCreate, SotuvOut, SotuvUpdate
from app.services.buyurtma import buyurtma_tekshir
from app.services.ombor import Mahsulot, qoldiq_royxati, qoldiqni_qulfla_va_tekshir
from app.utils.deps import eng_erta_sana, rol_kerak
from app.utils.security import bugun, hozir
from app.utils.tekshir import faol_bormi

router = APIRouter(tags=["Sotuv"])

sotuv_xodimi = rol_kerak(Rol.bos, Rol.admin, Rol.boshqaruvchi, Rol.sotuvchi)
faqat_bos = rol_kerak(Rol.bos)

_NARX_TAQIQ = HTTPException(status.HTTP_403_FORBIDDEN, "Нархни фақат бос киритади")
_SOTUV_YOQ = HTTPException(status.HTTP_404_NOT_FOUND, "Сотув топилмади")


# =====================================================================
# Ombor: tayyor mahsulot qoldig'i
# =====================================================================

@router.get("/ombor/tayyor-mahsulot", response_model=list[QoldiqOut])
async def tayyor_mahsulot(
    model_id: int | None = None,
    tur_id: int | None = None,
    faqat_bori: bool = True,
    _: Foydalanuvchi = Depends(sotuv_xodimi),
    db: AsyncSession = Depends(get_db),
):
    """"Омборда: 60 та". `faqat_bori=true` bo'lsa, qoldig'i 0 bo'lganlar chiqmaydi."""
    royxat = await qoldiq_royxati(db, model_id, tur_id)
    return [r for r in royxat if r["qoldiq"] > 0] if faqat_bori else royxat


# =====================================================================
# Mijozlar
# =====================================================================

@router.get("/mijozlar", response_model=list[MijozOut])
async def mijozlar(
    qidiruv: str | None = Query(default=None, max_length=50),
    faqat_faol: bool = True,
    _: Foydalanuvchi = Depends(sotuv_xodimi),
    db: AsyncSession = Depends(get_db),
):
    q = select(Mijoz).order_by(Mijoz.nomi)
    if faqat_faol:
        q = q.where(Mijoz.faol.is_(True))
    if qidiruv:
        naqsh = f"%{qidiruv.strip()}%"  # ORM parametr sifatida yuboradi: SQL injection bo'lmaydi
        q = q.where(or_(Mijoz.nomi.like(naqsh), Mijoz.telefon.like(naqsh)))
    return (await db.execute(q)).scalars().all()


@router.post("/mijozlar", response_model=MijozOut, status_code=status.HTTP_201_CREATED)
async def mijoz_qoshish(
    body: MijozCreate,
    _: Foydalanuvchi = Depends(sotuv_xodimi),
    db: AsyncSession = Depends(get_db),
):
    if body.uuid:
        bor = (await db.execute(select(Mijoz).where(Mijoz.uuid == str(body.uuid)))).scalar_one_or_none()
        if bor:
            return bor  # takroriy so'rov (offline navbatdan qayta yuborilgan): yangisi yaratilmaydi
    data = body.model_dump(exclude={"uuid"})
    x = Mijoz(**data, **({"uuid": str(body.uuid)} if body.uuid else {}))
    db.add(x)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Бу номли мижоз аллақачон бор")
    await db.refresh(x)
    return x


@router.put("/mijozlar/{mid}", response_model=MijozOut)
async def mijoz_ozgartirish(
    mid: int,
    body: MijozUpdate,
    _: Foydalanuvchi = Depends(faqat_bos),
    db: AsyncSession = Depends(get_db),
):
    x = await db.get(Mijoz, mid)
    if x is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Мижоз топилмади")
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is None and k in ("nomi", "faol"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"'{k}' бўш бўлиши мумкин эмас")
        setattr(x, k, v)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Бу номли мижоз аллақачон бор")
    await db.refresh(x)
    return x


@router.delete("/mijozlar/{mid}", status_code=status.HTTP_204_NO_CONTENT)
async def mijoz_ochirish(mid: int, _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    """Sotuvi bo'lmagan mijozgina o'chadi. Aks holda → 409, o'rniga `faol = false` qilinadi."""
    x = await db.get(Mijoz, mid)
    if x is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Мижоз топилмади")
    await db.delete(x)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Бу мижозга сотув қилинган. Ўчириш ўрнига нофаол қилинг")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =====================================================================
# Sotuvlar
# =====================================================================

def _chiqar(s: Sotuv, f: Foydalanuvchi) -> SotuvOut:
    """Bosga narx bilan, qolganlarga narxsiz."""
    return SotuvBosOut.model_validate(s) if f.rol == Rol.bos else SotuvOut.model_validate(s)



async def _sotuvni_ol(db: AsyncSession, sid: int, f: Foydalanuvchi, tahrir: bool = False) -> Sotuv:
    """Ko'rish: bos hammasini, qolganlar faqat o'zinikini. Tahrir: qolganlar faqat bugungisini."""
    q = select(Sotuv).where(Sotuv.id == sid, Sotuv.ochirilgan.is_(None))
    if tahrir:
        q = q.with_for_update()
    s = (await db.execute(q)).scalar_one_or_none()
    if s is None or (f.rol != Rol.bos and s.bergan_id != f.id):
        raise _SOTUV_YOQ  # begona sotuv: borligini ham oshkor qilmaymiz
    if tahrir and f.rol != Rol.bos and s.sana < eng_erta_sana(db):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Фақат бугунги сотувни ўзгартириш мумкин. Бошқасини бос тузатади")
    return s


@router.post(
    "/sotuvlar",
    response_model=None,
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": SotuvBosOut, "description": "bos: narx bilan; admin/sotuvchi: narxsiz (SotuvOut)"}},
)
async def sotuv_qoshish(
    body: SotuvCreate,
    f: Foydalanuvchi = Depends(sotuv_xodimi),
    db: AsyncSession = Depends(get_db),
) -> SotuvOut:
    if f.rol != Rol.bos:
        if body.narx is not None:
            raise _NARX_TAQIQ
        if body.sana is not None and not (eng_erta_sana(db) <= body.sana <= bugun()):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Фақат бугунги сана билан сотиш мумкин")

    # Takroriy so'rov (offline navbatdan qayta yuborilgan): ikkinchi marta sotilmaydi
    if body.uuid:
        bor = (await db.execute(select(Sotuv).where(Sotuv.uuid == str(body.uuid)))).scalar_one_or_none()
        if bor:
            if bor.bergan_id != f.id:
                raise HTTPException(status.HTTP_409_CONFLICT, "Бу uuid бошқа сотувга тегишли")
            return _chiqar(bor, f)

    await faol_bormi(db, Model, body.model_id, "модел")
    await faol_bormi(db, MahsulotTuri, body.tur_id, "тур")
    await faol_bormi(db, Rang, body.rang_id, "ранг")
    await faol_bormi(db, Razmer, body.razmer_id, "размер")
    mijoz_id = body.mijoz_id
    if body.mijoz_uuid is not None:
        if mijoz_id is not None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "mijoz_id ёки mijoz_uuid'дан фақат биттасини юборинг")
        mijoz_id = await db.scalar(select(Mijoz.id).where(Mijoz.uuid == str(body.mijoz_uuid)))
        if mijoz_id is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Бундай мижоз йўқ (аввал мижозни юборинг)")
    await faol_bormi(db, Mijoz, mijoz_id, "мижоз")

    # Buyurtma bo'yicha berilsa: model mos bo'lishi, mijoz esa buyurtmadagi mijoz bo'lishi kerak
    buyurtma = await buyurtma_tekshir(db, body.buyurtma_id, body.model_id, tugaganga_ruxsat=True)
    if buyurtma is not None and buyurtma.mijoz_id is not None:
        if mijoz_id is not None and mijoz_id != buyurtma.mijoz_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Бу буюртма бошқа мижозники")
        mijoz_id = buyurtma.mijoz_id

    m = Mahsulot(body.model_id, body.tur_id, body.rang_id, body.razmer_id)
    await qoldiqni_qulfla_va_tekshir(db, m, body.soni)

    s = Sotuv(
        sana=body.sana or bugun(),
        model_id=body.model_id,
        tur_id=body.tur_id,
        rang_id=body.rang_id,
        razmer_id=body.razmer_id,
        soni=body.soni,
        mijoz_id=mijoz_id,
        buyurtma_id=body.buyurtma_id,
        narx=body.narx,
        izoh=body.izoh,
        bergan_id=f.id,  # klient emas, server qo'yadi
        **({"uuid": str(body.uuid)} if body.uuid else {}),
    )
    db.add(s)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Сотувни сақлаб бўлмади, қайта уриниб кўринг")
    await db.refresh(s)
    return _chiqar(s, f)


@router.get(
    "/sotuvlar",
    response_model=None,
    responses={200: {"model": list[SotuvBosOut], "description": "bos: hammasi narx bilan; admin/sotuvchi: faqat o'zi bergani, narxsiz"}},
)
async def sotuvlar(
    sana: date | None = None,
    dan: date | None = None,
    gacha: date | None = None,
    mijoz_id: int | None = None,
    model_id: int | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    f: Foydalanuvchi = Depends(sotuv_xodimi),
    db: AsyncSession = Depends(get_db),
) -> list[SotuvOut]:
    q = select(Sotuv).where(Sotuv.ochirilgan.is_(None)).order_by(Sotuv.id.desc()).limit(limit)
    if f.rol != Rol.bos:
        q = q.where(Sotuv.bergan_id == f.id)
    if sana:
        q = q.where(Sotuv.sana == sana)
    if dan:
        q = q.where(Sotuv.sana >= dan)
    if gacha:
        q = q.where(Sotuv.sana <= gacha)
    if mijoz_id:
        q = q.where(Sotuv.mijoz_id == mijoz_id)
    if model_id:
        q = q.where(Sotuv.model_id == model_id)
    return [_chiqar(s, f) for s in (await db.execute(q)).scalars()]


@router.get("/sotuvlar/{sid}", response_model=None, responses={200: {"model": SotuvBosOut}})
async def sotuv(sid: int, f: Foydalanuvchi = Depends(sotuv_xodimi), db: AsyncSession = Depends(get_db)) -> SotuvOut:
    return _chiqar(await _sotuvni_ol(db, sid, f), f)


@router.put("/sotuvlar/{sid}", response_model=None, responses={200: {"model": SotuvBosOut}})
async def sotuv_ozgartirish(
    sid: int,
    body: SotuvUpdate,
    f: Foydalanuvchi = Depends(sotuv_xodimi),
    db: AsyncSession = Depends(get_db),
) -> SotuvOut:
    data = body.model_dump(exclude_unset=True)
    if "narx" in data and f.rol != Rol.bos:
        raise _NARX_TAQIQ
    if "soni" in data and data["soni"] is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "'soni' бўш бўлиши мумкин эмас")

    s = await _sotuvni_ol(db, sid, f, tahrir=True)
    if "mijoz_id" in data:
        await faol_bormi(db, Mijoz, data["mijoz_id"], "мижоз")
    if "soni" in data and data["soni"] > s.soni:
        m = Mahsulot(s.model_id, s.tur_id, s.rang_id, s.razmer_id)
        await qoldiqni_qulfla_va_tekshir(db, m, data["soni"], sotuvsiz_id=s.id)

    for k, v in data.items():
        setattr(s, k, v)
    await db.commit()
    await db.refresh(s)
    return _chiqar(s, f)


@router.delete("/sotuvlar/{sid}", status_code=status.HTTP_204_NO_CONTENT)
async def sotuv_ochirish(sid: int, f: Foydalanuvchi = Depends(sotuv_xodimi), db: AsyncSession = Depends(get_db)):
    """Sotuv bazadan o'chmaydi, `ochirilgan` belgilanadi: mahsulot omborga "qaytadi", tarix qoladi."""
    s = await _sotuvni_ol(db, sid, f, tahrir=True)
    s.ochirilgan = hozir()
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
