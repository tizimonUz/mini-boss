"""Rasmlar: mahsulot (model), mato va xodim profil rasmi, har biriga bitta.

| Amal (admin = admin va boshqaruvchi) | bos | admin | sotuvchi | tikuvchi |
|------------------------------------|-----|-------|----------|----------|
| Model rasmini yuklash / o'chirish  | ✅  | ❌    | ❌       | ❌       |
| Mato rasmini yuklash / o'chirish   | ✅  | ✅    | ❌       | ❌       |
| O'z profil rasmi (/auth/men/rasm)  | ✅  | ✅    | ✅       | ✅       |
| Xodim rasmi (/foydalanuvchilar/..) | ✅  | ❌    | ❌       | ❌       |
| Rasmni ko'rish (/rasmlar/...)      | ✅  | ✅    | ✅       | ✅       |

Yangi rasm yuklansa, eskisi diskdan o'chadi. Rasm o'zgarishi audit jurnaliga avtomatik yoziladi.
"""
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Foydalanuvchi, Mato, Model
from app.models.enums import Rol
from app.schemas.foydalanuvchilar import FoydalanuvchiOut
from app.schemas.matolar import MatoOut
from app.schemas.modellar import ModelOut
from app.services.rasm import fayl_yoli, rasm_ochir, rasm_saqla
from app.utils.deps import joriy_foydalanuvchi, rol_kerak

router = APIRouter(tags=["Rasmlar"])

faqat_bos = rol_kerak(Rol.bos)
bos_yoki_admin = rol_kerak(Rol.bos, Rol.admin, Rol.boshqaruvchi)


async def _yukla(db: AsyncSession, obj, fayl: UploadFile, kategoriya: str):
    yangi = await rasm_saqla(fayl, kategoriya)
    eski = obj.rasm
    obj.rasm = yangi
    try:
        await db.commit()
    except Exception:
        rasm_ochir(yangi)  # bazaga yozilmadi: yangi fayl ham qolmasin
        raise
    rasm_ochir(eski)
    await db.refresh(obj)
    return obj


async def _ochir(db: AsyncSession, obj) -> Response:
    eski = obj.rasm
    if not eski:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Расм йўқ")
    obj.rasm = None
    await db.commit()
    rasm_ochir(eski)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _ol(db: AsyncSession, jadval, id_: int, nom: str):
    x = await db.get(jadval, id_)
    if x is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{nom} топилмади")
    return x


@router.put("/modellar/{mid}/rasm", response_model=ModelOut)
async def model_rasmi(mid: int, fayl: UploadFile = File(..., description="JPG, PNG yoki WEBP, 5 MB gacha"),
                      _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    """Mahsulot rasmi. Eski rasm (bo'lsa) almashtiriladi."""
    return await _yukla(db, await _ol(db, Model, mid, "Модел"), fayl, "modellar")


@router.delete("/modellar/{mid}/rasm", status_code=status.HTTP_204_NO_CONTENT)
async def model_rasmini_ochirish(mid: int, _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    return await _ochir(db, await _ol(db, Model, mid, "Модел"))


@router.put("/matolar/{mid}/rasm", response_model=MatoOut)
async def mato_rasmi(mid: int, fayl: UploadFile = File(..., description="JPG, PNG yoki WEBP, 5 MB gacha"),
                     _: Foydalanuvchi = Depends(bos_yoki_admin), db: AsyncSession = Depends(get_db)):
    """Xomashyo (mato) rasmi. Eski rasm (bo'lsa) almashtiriladi."""
    return await _yukla(db, await _ol(db, Mato, mid, "Мато"), fayl, "matolar")


@router.delete("/matolar/{mid}/rasm", status_code=status.HTTP_204_NO_CONTENT)
async def mato_rasmini_ochirish(mid: int, _: Foydalanuvchi = Depends(bos_yoki_admin), db: AsyncSession = Depends(get_db)):
    return await _ochir(db, await _ol(db, Mato, mid, "Мато"))


_RASM_FAYL = File(..., description="JPG, PNG yoki WEBP, 5 MB gacha")


@router.put("/auth/men/rasm", response_model=FoydalanuvchiOut, tags=["Kirish"])
async def mening_rasmim(fayl: UploadFile = _RASM_FAYL,
                        f: Foydalanuvchi = Depends(joriy_foydalanuvchi), db: AsyncSession = Depends(get_db)):
    """O'z profil rasmi (har qanday rol). Eski rasm almashtiriladi."""
    return await _yukla(db, f, fayl, "xodimlar")


@router.delete("/auth/men/rasm", status_code=status.HTTP_204_NO_CONTENT, tags=["Kirish"])
async def mening_rasmimni_ochirish(f: Foydalanuvchi = Depends(joriy_foydalanuvchi), db: AsyncSession = Depends(get_db)):
    return await _ochir(db, f)


@router.put("/foydalanuvchilar/{fid}/rasm", response_model=FoydalanuvchiOut, tags=["Foydalanuvchilar"])
async def xodim_rasmi(fid: int, fayl: UploadFile = _RASM_FAYL,
                      _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    """Bos istalgan xodimning profil rasmini qo'yadi/almashtiradi."""
    return await _yukla(db, await _ol(db, Foydalanuvchi, fid, "Фойдаланувчи"), fayl, "xodimlar")


@router.delete("/foydalanuvchilar/{fid}/rasm", status_code=status.HTTP_204_NO_CONTENT, tags=["Foydalanuvchilar"])
async def xodim_rasmini_ochirish(fid: int, _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    return await _ochir(db, await _ol(db, Foydalanuvchi, fid, "Фойдаланувчи"))


@router.get("/rasmlar/{kategoriya}/{nom}", response_class=FileResponse)
async def rasm(kategoriya: str, nom: str, _: Foydalanuvchi = Depends(joriy_foydalanuvchi)):
    """Rasm faylining o'zi. Faqat kirgan foydalanuvchiga beriladi.
    Fayl nomi tasodifiy va o'zgarmas: ilova uni bemalol keshlab qo'yishi mumkin."""
    return FileResponse(
        fayl_yoli(kategoriya, nom),
        media_type="image/webp",
        headers={"Cache-Control": "private, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"},
    )
