"""Bo'limlar: Бичув, Тикув, Аверлок...  Yaratish/o'zgartirish faqat bosda."""
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Bolim, Foydalanuvchi
from app.models.enums import Rol
from app.schemas.bolimlar import BolimCreate, BolimOut, BolimUpdate
from app.schemas.foydalanuvchilar import FoydalanuvchiQisqaOut
from app.utils.deps import rol_kerak, ruxsatli_bolimlar

router = APIRouter(prefix="/bolimlar", tags=["Bo'limlar"])

_NOM_BAND = HTTPException(status.HTTP_409_CONFLICT, "Бу номли бўлим аллақачон бор")


async def _bolim_ol(db: AsyncSession, bolim_id: int) -> Bolim:
    b = await db.get(Bolim, bolim_id)
    if b is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Бўлим топилмади")
    return b


@router.get("", response_model=list[BolimOut])
async def bolimlar_royxati(
    faqat_faol: bool = True,
    f: Foydalanuvchi = Depends(rol_kerak(Rol.bos, Rol.admin, Rol.boshqaruvchi)),
    db: AsyncSession = Depends(get_db),
):
    """bos, admin, boshqaruvchi: hamma faol bo'limlar (o'chirilganlarini faqat bos). sotuvchi: ruxsat yo'q."""
    q = select(Bolim).order_by(Bolim.tartib, Bolim.id)
    if faqat_faol or f.rol != Rol.bos:  # o'chirilgan bo'limlarni faqat bos ko'radi
        q = q.where(Bolim.faol.is_(True))
    return (await db.execute(q)).scalars().all()


@router.post("", response_model=BolimOut, status_code=status.HTTP_201_CREATED)
async def bolim_qoshish(
    body: BolimCreate,
    _: Foydalanuvchi = Depends(rol_kerak(Rol.bos)),
    db: AsyncSession = Depends(get_db),
):
    b = Bolim(**body.model_dump())
    db.add(b)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _NOM_BAND
    await db.refresh(b)
    return b


@router.put("/{bolim_id}", response_model=BolimOut)
async def bolim_ozgartirish(
    bolim_id: int,
    body: BolimUpdate,
    _: Foydalanuvchi = Depends(rol_kerak(Rol.bos)),
    db: AsyncSession = Depends(get_db),
):
    b = await _bolim_ol(db, bolim_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"'{k}' бўш бўлиши мумкин эмас")
        setattr(b, k, v)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _NOM_BAND
    await db.refresh(b)
    return b


@router.delete("/{bolim_id}", status_code=status.HTTP_204_NO_CONTENT)
async def bolim_ochirish(
    bolim_id: int,
    _: Foydalanuvchi = Depends(rol_kerak(Rol.bos)),
    db: AsyncSession = Depends(get_db),
):
    """Faqat bo'sh bo'lim o'chadi. Ishchilari yoki tarixi bor bo'limni o'chirib bo'lmaydi:
    uning o'rniga `faol = false` qilinadi (PUT orqali)."""
    b = await _bolim_ol(db, bolim_id)
    ishchilar = await db.scalar(select(func.count()).where(Foydalanuvchi.bolim_id == bolim_id))
    if ishchilar:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Бўлимда {ishchilar} та ходим бор. Ўчириш ўрнига бўлимни нофаол қилинг",
        )
    await db.delete(b)
    try:
        await db.commit()
    except IntegrityError:  # keyinchalik ish_yozuvlari va h.k. bog'langan bo'lsa
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Бўлимнинг тарихи бор. Ўчириш ўрнига нофаол қилинг")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{bolim_id}/ishchilar", response_model=list[FoydalanuvchiQisqaOut])
async def bolim_ishchilari(
    bolim_id: int,
    f: Foydalanuvchi = Depends(rol_kerak(Rol.bos, Rol.admin, Rol.boshqaruvchi)),
    db: AsyncSession = Depends(get_db),
):
    """"Иш ёзиш" ekranida kimga yozish ro'yxati. Boshqaruvchi faqat o'ziga biriktirilgan bo'limni ko'radi."""
    ruxsat = await ruxsatli_bolimlar(db, f)
    if ruxsat is not None and bolim_id not in ruxsat:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Бу бўлимга рухсат йўқ")
    await _bolim_ol(db, bolim_id)
    rows = await db.execute(
        select(Foydalanuvchi)
        .where(
            Foydalanuvchi.bolim_id == bolim_id,
            Foydalanuvchi.rol == Rol.tikuvchi,
            Foydalanuvchi.faol.is_(True),
        )
        .order_by(Foydalanuvchi.fio)
    )
    return rows.scalars().all()
