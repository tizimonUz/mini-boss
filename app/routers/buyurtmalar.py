"""Buyurtmalar ("Заказ").

Ruxsatlar (ruxsatlar_fastapi.md 4.8). "admin" ustuni = admin va boshqaruvchi:
| Amal                                    | bos | admin    | sotuvchi | tikuvchi |
|-----------------------------------------|-----|----------|----------|----------|
| Ro'yxat, bajarilishi (340/1000, 34%)    | ✅  | ✅ o'qish | ✅ o'qish | ❌       |
| Yaratish, tahrirlash, o'chirish         | ✅  | ❌       | ❌       | ❌       |

Sotuvchi buyurtmani ko'radi, chunki sotuvni buyurtmaga bog'laydi (mijozga tayyor buyurtma beriladi).
Holat: yangi → jarayonda (birinchi ish yozuvi tushganda avtomatik) → tugadi / bekor (bos).
"""
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Buyurtma, BuyurtmaTarkibi, Foydalanuvchi, MahsulotTuri, Mijoz, Model, Rang, Razmer
from app.models.enums import BuyurtmaHolat, Rol
from app.schemas.buyurtmalar import BuyurtmaCreate, BuyurtmaOut, BuyurtmaToliqOut, BuyurtmaUpdate, TarkibQator
from app.services.buyurtma import royxat_chiqar, toliq_chiqar
from app.utils.deps import rol_kerak
from app.utils.tekshir import faol_bormi

router = APIRouter(prefix="/buyurtmalar", tags=["Buyurtmalar"])

koruvchi = rol_kerak(Rol.bos, Rol.admin, Rol.boshqaruvchi, Rol.sotuvchi)
faqat_bos = rol_kerak(Rol.bos)


async def _ol(db: AsyncSession, bid: int, qulf: bool = False) -> Buyurtma:
    q = select(Buyurtma).where(Buyurtma.id == bid)
    if qulf:
        q = q.with_for_update()
    b = (await db.execute(q)).scalar_one_or_none()
    if b is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Буюртма топилмади")
    return b


async def _tarkib_tekshir(db: AsyncSession, tarkib: list[TarkibQator]) -> None:
    for q in tarkib:
        await faol_bormi(db, MahsulotTuri, q.tur_id, "тур")
        await faol_bormi(db, Rang, q.rang_id, "ранг")
        await faol_bormi(db, Razmer, q.razmer_id, "размер")


@router.get("", response_model=list[BuyurtmaOut])
async def buyurtmalar(
    holat: BuyurtmaHolat | None = None,
    mijoz_id: int | None = None,
    model_id: int | None = None,
    faqat_faol: bool = True,
    _: Foydalanuvchi = Depends(koruvchi),
    db: AsyncSession = Depends(get_db),
):
    """`faqat_faol=true`: yangi va jarayondagilar. Har birida bajarilish foizi."""
    q = select(Buyurtma).order_by(Buyurtma.muddat.is_(None), Buyurtma.muddat, Buyurtma.id.desc())
    if holat:
        q = q.where(Buyurtma.holat == holat)
    elif faqat_faol:
        q = q.where(Buyurtma.holat.in_([BuyurtmaHolat.yangi, BuyurtmaHolat.jarayonda]))
    if mijoz_id:
        q = q.where(Buyurtma.mijoz_id == mijoz_id)
    if model_id:
        q = q.where(Buyurtma.model_id == model_id)
    return await royxat_chiqar(db, list((await db.execute(q)).scalars()))


@router.get("/{bid}", response_model=BuyurtmaToliqOut)
@router.get("/{bid}/holat", response_model=BuyurtmaToliqOut, include_in_schema=False)
async def buyurtma(bid: int, _: Foydalanuvchi = Depends(koruvchi), db: AsyncSession = Depends(get_db)):
    """Buyurtma va tarkibi bo'yicha bajarilish: "Эркак, қора, XL: 120/200 (60%)"."""
    return await toliq_chiqar(db, await _ol(db, bid))


@router.post("", response_model=BuyurtmaToliqOut, status_code=status.HTTP_201_CREATED)
async def buyurtma_qoshish(body: BuyurtmaCreate, f: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    await faol_bormi(db, Model, body.model_id, "модел")
    await faol_bormi(db, Mijoz, body.mijoz_id, "мижоз")
    await _tarkib_tekshir(db, body.tarkib)
    b = Buyurtma(
        model_id=body.model_id, mijoz_id=body.mijoz_id, reja_soni=body.reja_soni, muddat=body.muddat,
        izoh=body.izoh, holat=BuyurtmaHolat.yangi, yaratgan_id=f.id,
    )
    db.add(b)
    await db.flush()
    db.add_all(BuyurtmaTarkibi(buyurtma_id=b.id, **q.model_dump()) for q in body.tarkib)
    await db.commit()
    await db.refresh(b)
    return await toliq_chiqar(db, b)


@router.put("/{bid}", response_model=BuyurtmaToliqOut)
async def buyurtma_ozgartirish(bid: int, body: BuyurtmaUpdate, _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    b = await _ol(db, bid, qulf=True)
    data = body.model_dump(exclude_unset=True, exclude={"tarkib"})
    for k in ("reja_soni", "holat"):
        if k in data and data[k] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"'{k}' бўш бўлиши мумкин эмас")
    if data.get("mijoz_id") is not None:
        await faol_bormi(db, Mijoz, data["mijoz_id"], "мижоз")

    if body.tarkib is not None:
        await _tarkib_tekshir(db, body.tarkib)
        if body.tarkib:
            jami = sum(q.soni for q in body.tarkib)
            if "reja_soni" in data and data["reja_soni"] != jami:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, f"reja_soni ({data['reja_soni']}) таркиб йиғиндисига ({jami}) тенг эмас")
            data["reja_soni"] = jami
        await db.execute(delete(BuyurtmaTarkibi).where(BuyurtmaTarkibi.buyurtma_id == b.id))
        db.add_all(BuyurtmaTarkibi(buyurtma_id=b.id, **q.model_dump()) for q in body.tarkib)
        # Tarkib alohida jadvalda: buyurtmaning o'zi o'zgarmasa ham, sinxron uni "yangilangan" deb ko'rishi kerak
        b.yangilangan = func.now()

    for k, v in data.items():
        setattr(b, k, v)
    await db.commit()
    await db.refresh(b)
    return await toliq_chiqar(db, b)


@router.delete("/{bid}", status_code=status.HTTP_204_NO_CONTENT)
async def buyurtma_ochirish(bid: int, _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    """Hech narsa bog'lanmagan buyurtmagina o'chadi. Aks holda → 409, o'rniga holat = bekor qilinadi."""
    b = await _ol(db, bid)
    await db.delete(b)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Буюртмага иш ёзуви, сотув ёки мато боғланган. Ўчириш ўрнига ҳолатини «бекор» қилинг",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
