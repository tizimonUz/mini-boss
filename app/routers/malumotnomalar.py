"""Ma'lumotnomalar: modellar, mahsulot turlari, ranglar, razmerlar.

Ko'rish: hamma kirgan xodim (sotuv va ish yozish oynalarida tanlash uchun kerak).
Qo'shish / o'zgartirish / o'chirish: faqat bos.
"""
from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import Base, get_db
from app.models import MahsulotTuri, Model, Rang, Razmer
from app.models.enums import Rol
from app.schemas.mahsulot_turlari import MahsulotTuriCreate, MahsulotTuriOut, MahsulotTuriUpdate
from app.schemas.modellar import ModelCreate, ModelOut, ModelUpdate
from app.schemas.ranglar import RangCreate, RangOut, RangUpdate
from app.schemas.razmerlar import RazmerCreate, RazmerOut, RazmerUpdate
from app.services.rasm import rasm_ochir
from app.utils.deps import joriy_foydalanuvchi, rol_kerak

router = APIRouter(tags=["Ma'lumotnomalar"])
faqat_bos = rol_kerak(Rol.bos)


def _crud(
    prefix: str,
    jadval: type[Base],
    create: type[BaseModel],
    update_: type[BaseModel],
    out: type[BaseModel],
    nom: str,
    tartib,
) -> None:
    """Bitta ma'lumotnoma uchun 4 ta endpoint yaratadi: GET, POST, PUT, DELETE."""

    async def ol(db: AsyncSession, id_: int):
        x = await db.get(jadval, id_)
        if x is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"{nom} топилмади")
        return x

    async def saqla(db: AsyncSession):
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise HTTPException(status.HTTP_409_CONFLICT, f"Бу номли {nom.lower()} аллақачон бор")

    @router.get(f"/{prefix}", response_model=list[out], name=f"{prefix}_royxat")
    async def royxat(
        faqat_faol: bool = True,
        _=Depends(joriy_foydalanuvchi),
        db: AsyncSession = Depends(get_db),
    ):
        q = select(jadval).order_by(*tartib)
        if faqat_faol:
            q = q.where(jadval.faol.is_(True))
        return (await db.execute(q)).scalars().all()

    @router.post(f"/{prefix}", response_model=out, status_code=201, name=f"{prefix}_qoshish")
    async def qoshish(body: create, _=Depends(faqat_bos), db: AsyncSession = Depends(get_db)):  # type: ignore[valid-type]
        x = jadval(**body.model_dump())
        db.add(x)
        await saqla(db)
        await db.refresh(x)
        return x

    @router.put(f"/{prefix}/{{id_}}", response_model=out, name=f"{prefix}_ozgartirish")
    async def ozgartirish(id_: int, body: update_, _=Depends(faqat_bos), db: AsyncSession = Depends(get_db)):  # type: ignore[valid-type]
        x = await ol(db, id_)
        for k, v in body.model_dump(exclude_unset=True).items():
            if v is None and k in ("nomi", "faol", "tartib"):
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"'{k}' бўш бўлиши мумкин эмас")
            setattr(x, k, v)
        await saqla(db)
        await db.refresh(x)
        return x

    @router.delete(f"/{prefix}/{{id_}}", status_code=204, name=f"{prefix}_ochirish")
    async def ochirish(id_: int, _=Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
        """Ishlatilmagan bo'lsagina o'chadi. Sotuv yoki ish yozuvida ishlatilgan bo'lsa → 409,
        uning o'rniga `faol = false` qilinadi (ro'yxatlardan yo'qoladi, tarix saqlanadi)."""
        x = await ol(db, id_)
        rasm = getattr(x, "rasm", None)
        await db.delete(x)
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Бу {nom.lower()} ишлатилган. Ўчириш ўрнига нофаол қилинг",
            )
        rasm_ochir(rasm)  # yozuv o'chdi: rasm fayli ham diskda qolmasin
        return Response(status_code=204)


_crud("modellar", Model, ModelCreate, ModelUpdate, ModelOut, "Модел", (Model.nomi,))
_crud("mahsulot-turlari", MahsulotTuri, MahsulotTuriCreate, MahsulotTuriUpdate, MahsulotTuriOut, "Тур", (MahsulotTuri.nomi,))
_crud("ranglar", Rang, RangCreate, RangUpdate, RangOut, "Ранг", (Rang.nomi,))
_crud("razmerlar", Razmer, RazmerCreate, RazmerUpdate, RazmerOut, "Размер", (Razmer.tartib, Razmer.nomi))


class MalumotnomalarOut(BaseModel):
    modellar: list[ModelOut]
    mahsulot_turlari: list[MahsulotTuriOut]
    ranglar: list[RangOut]
    razmerlar: list[RazmerOut]


@router.get("/malumotnomalar", response_model=MalumotnomalarOut)
async def hammasi(_=Depends(joriy_foydalanuvchi), db: AsyncSession = Depends(get_db)):
    """Hamma faol ma'lumotnomalar bitta so'rovda. Ilova ochilganda shuni olib, telefonda saqlab qo'yadi
    (internet bo'lmasa ham sotuv oynasida tanlash ishlaydi)."""

    async def ol(jadval, *tartib):
        return (await db.execute(select(jadval).where(jadval.faol.is_(True)).order_by(*tartib))).scalars().all()

    return {
        "modellar": await ol(Model, Model.nomi),
        "mahsulot_turlari": await ol(MahsulotTuri, MahsulotTuri.nomi),
        "ranglar": await ol(Rang, Rang.nomi),
        "razmerlar": await ol(Razmer, Razmer.tartib, Razmer.nomi),
    }
