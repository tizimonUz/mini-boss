"""Foydalanuvchilarni boshqarish (Бошлиқ → Бошқарувчилар plitkasi).

Qoidalar (ruxsatlar_fastapi.md 4.7, 2026-12-02 tuzilmasi bilan):
- Yaratish, tahrirlash (telefon/login ham), parol tiklash, bloklash, xodim rasmi: faqat bos.
- Xodimning o'zi: ism, familiya, fio, profil rasmi, parol (`/auth/men...`). Telefonini o'zi o'zgartira olmaydi.
- Admin (asosiy boshqaruvchi): hamma faol tikuvchi va boshqaruvchilarni qisqa ko'rinishda ko'radi (telefonsiz).
- Boshqaruvchi: faqat o'z bo'limlaridagi faol tikuvchilarni qisqa ko'rinishda ko'radi.
- Tikuvchi ilovaga kirmaydi: telefoni ixtiyoriy, paroli yo'q. Boshqa rolga o'tkazilsa, telefon va parol kerak.
- Tikuvchi faqat o'zini ko'radi. Sotuvchi xodimlar ro'yxatini ko'rmaydi.
- DELETE yo'q: xodimning tarixi bor, faqat bloklanadi.
- Oxirgi faol bos bloklanmaydi va roli tushirilmaydi.
"""
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Bolim, BoshqaruvchiBolim, Foydalanuvchi, KirishSessiyasi
from app.models.enums import NAZORATCHILAR, Rol
from app.schemas.boshqaruvchi_bolimlari import BolimlarBiriktirish
from app.schemas.foydalanuvchilar import (
    FoydalanuvchiCreate,
    FoydalanuvchiOut,
    FoydalanuvchiQisqaOut,
    FoydalanuvchiUpdate,
    ParolTiklash,
)
from app.utils.deps import joriy_foydalanuvchi, rol_kerak, ruxsatli_bolimlar
from app.utils.security import hozir, parol_hash

router = APIRouter(prefix="/foydalanuvchilar", tags=["Foydalanuvchilar"])

_TELEFON_BAND = HTTPException(status.HTTP_409_CONFLICT, "Бу телефон рақам билан фойдаланувчи аллақачон бор")
_TOPILMADI = HTTPException(status.HTTP_404_NOT_FOUND, "Фойдаланувчи топилмади")

faqat_bos = rol_kerak(Rol.bos)


# ---------- Yordamchi funksiyalar ----------

async def _ol(db: AsyncSession, fid: int, qulf: bool = False) -> Foydalanuvchi:
    q = select(Foydalanuvchi).where(Foydalanuvchi.id == fid)
    if qulf:
        q = q.with_for_update()
    f = (await db.execute(q)).scalar_one_or_none()
    if f is None:
        raise _TOPILMADI
    return f


async def _bolim_tekshir(db: AsyncSession, bolim_id: int | None) -> None:
    if bolim_id is None:
        return
    b = await db.get(Bolim, bolim_id)
    if b is None or not b.faol:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Бундай фаол бўлим йўқ")


async def _oxirgi_bosmi(db: AsyncSession, f: Foydalanuvchi) -> bool:
    if f.rol != Rol.bos or not f.faol:
        return False
    boshqalar = await db.scalar(
        select(func.count()).where(
            Foydalanuvchi.rol == Rol.bos,
            Foydalanuvchi.faol.is_(True),
            Foydalanuvchi.id != f.id,
        )
    )
    return boshqalar == 0


async def _sessiyalarni_yop(db: AsyncSession, fid: int) -> None:
    """Foydalanuvchining hamma qurilmalardagi sessiyalarini yopish (tokenlari darrov ishlamay qoladi)."""
    await db.execute(
        update(KirishSessiyasi)
        .where(KirishSessiyasi.foydalanuvchi_id == fid, KirishSessiyasi.bekor_qilingan.is_(None))
        .values(bekor_qilingan=hozir())
    )


async def _saqla(db: AsyncSession) -> None:
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _TELEFON_BAND


# ---------- Ko'rish ----------

@router.get(
    "",
    response_model=None,
    responses={200: {"description": "bos: FoydalanuvchiOut ro'yxati; admin, boshqaruvchi: FoydalanuvchiQisqaOut ro'yxati"}},
)
async def royxat(
    rol: Rol | None = None,
    bolim_id: int | None = None,
    faqat_faol: bool = True,
    f: Foydalanuvchi = Depends(rol_kerak(Rol.bos, Rol.admin, Rol.boshqaruvchi)),
    db: AsyncSession = Depends(get_db),
) -> list[FoydalanuvchiOut] | list[FoydalanuvchiQisqaOut]:
    q = select(Foydalanuvchi).order_by(Foydalanuvchi.fio)
    if bolim_id is not None:
        q = q.where(Foydalanuvchi.bolim_id == bolim_id)

    if f.rol == Rol.bos:
        if rol is not None:
            q = q.where(Foydalanuvchi.rol == rol)
        if faqat_faol:
            q = q.where(Foydalanuvchi.faol.is_(True))
        return [FoydalanuvchiOut.model_validate(x) for x in (await db.execute(q)).scalars()]

    q = q.where(Foydalanuvchi.faol.is_(True))
    if f.rol == Rol.admin:
        # asosiy boshqaruvchi: hamma tikuvchilar va kuzatadigan boshqaruvchilari, qisqa ko'rinishda
        q = q.where(Foydalanuvchi.rol.in_([Rol.tikuvchi, Rol.boshqaruvchi]))
        if rol is not None:
            q = q.where(Foydalanuvchi.rol == rol)
    else:
        # boshqaruvchi: faqat o'z bo'limlaridagi tikuvchilar
        ruxsat = await ruxsatli_bolimlar(db, f) or set()
        q = q.where(Foydalanuvchi.rol == Rol.tikuvchi, Foydalanuvchi.bolim_id.in_(ruxsat))
    return [FoydalanuvchiQisqaOut.model_validate(x) for x in (await db.execute(q)).scalars()]


@router.get("/{fid}", response_model=None)
async def bittasi(
    fid: int,
    f: Foydalanuvchi = Depends(joriy_foydalanuvchi),
    db: AsyncSession = Depends(get_db),
) -> FoydalanuvchiOut | FoydalanuvchiQisqaOut:
    if f.rol == Rol.bos or f.id == fid:
        return FoydalanuvchiOut.model_validate(await _ol(db, fid) if f.id != fid else f)

    if f.rol in (Rol.admin, Rol.boshqaruvchi):
        x = await db.get(Foydalanuvchi, fid)
        if x and x.faol:
            if f.rol == Rol.admin and x.rol in (Rol.tikuvchi, Rol.boshqaruvchi):
                return FoydalanuvchiQisqaOut.model_validate(x)
            ruxsat = await ruxsatli_bolimlar(db, f) or set()
            if x.rol == Rol.tikuvchi and x.bolim_id in ruxsat:
                return FoydalanuvchiQisqaOut.model_validate(x)

    # Boshqa birovniki: borligini ham oshkor qilmaymiz
    raise _TOPILMADI


# ---------- Boshliq amallari ----------

@router.post("", response_model=FoydalanuvchiOut, status_code=status.HTTP_201_CREATED)
async def qoshish(
    body: FoydalanuvchiCreate,
    men: Foydalanuvchi = Depends(faqat_bos),
    db: AsyncSession = Depends(get_db),
):
    await _bolim_tekshir(db, body.bolim_id)
    x = Foydalanuvchi(
        fio=body.fio,
        ism=body.ism,
        familiya=body.familiya,
        tugilgan_sana=body.tugilgan_sana,
        manzil=body.manzil,
        qoshimcha_telefon=body.qoshimcha_telefon,
        telefon=body.telefon,
        parol_hash=parol_hash(body.parol) if body.parol else None,  # tikuvchida parol yo'q
        rol=body.rol,
        bolim_id=body.bolim_id,
        belgilangan_oylik=body.belgilangan_oylik,
        yaratgan_id=men.id,
    )
    db.add(x)
    await _saqla(db)
    await db.refresh(x)
    return x


@router.put("/{fid}", response_model=FoydalanuvchiOut)
async def ozgartirish(
    fid: int,
    body: FoydalanuvchiUpdate,
    men: Foydalanuvchi = Depends(faqat_bos),
    db: AsyncSession = Depends(get_db),
):
    x = await _ol(db, fid, qulf=True)
    data = body.model_dump(exclude_unset=True)

    for k in ("fio", "rol"):
        if k in data and data[k] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"'{k}' бўш бўлиши мумкин эмас")

    yangi_rol = data.get("rol", x.rol)
    yangi_bolim = data.get("bolim_id", x.bolim_id)

    if x.rol == Rol.bos and yangi_rol != Rol.bos and await _oxirgi_bosmi(db, x):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Охирги боснинг ролини ўзгартириб бўлмайди")
    if yangi_rol == Rol.tikuvchi and yangi_bolim is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Тикувчи учун бўлим танланиши шарт")
    if yangi_rol != Rol.tikuvchi:
        # Ilovaga kiradigan rol: login (telefon) va parol bo'lishi shart
        if data.get("telefon", x.telefon) is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Бу рол учун телефон рақам шарт")
        if x.parol_hash is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                "Аввал парол беринг (PUT /foydalanuvchilar/{id}/parol), кейин ролни ўзгартиринг")
    if "bolim_id" in data:
        await _bolim_tekshir(db, data["bolim_id"])
    if data.get("belgilangan_oylik") is not None and yangi_rol != Rol.sotuvchi:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Белгиланган ойлик фақат сотувчига қўйилади")

    rol_ozgardi = yangi_rol != x.rol
    for k, v in data.items():
        setattr(x, k, v)
    if yangi_rol != Rol.sotuvchi:
        x.belgilangan_oylik = None  # sotuvchi emas bo'lib qolsa, belgilangan oylik olib tashlanadi

    if rol_ozgardi:
        if yangi_rol == Rol.tikuvchi:
            x.parol_hash = None  # tikuvchi ilovaga kirmaydi
        # Boshqaruvchi emas bo'lib qolsa, bo'lim biriktirishlari olib tashlanadi
        if yangi_rol != Rol.boshqaruvchi:
            await db.execute(delete(BoshqaruvchiBolim).where(BoshqaruvchiBolim.boshqaruvchi_id == x.id))
        # Rol o'zgardi: eski tokenlar eski rolni ko'rsatadi, qayta kirsin
        await _sessiyalarni_yop(db, x.id)

    await _saqla(db)
    await db.refresh(x)
    return x


@router.put("/{fid}/parol", status_code=status.HTTP_204_NO_CONTENT)
async def parol_tiklash(
    fid: int,
    body: ParolTiklash,
    _: Foydalanuvchi = Depends(faqat_bos),
    db: AsyncSession = Depends(get_db),
):
    """Bos parolni tiklaydi. Foydalanuvchining barcha qurilmalardagi sessiyalari yopiladi
    va xato urinishlar bloki olib tashlanadi."""
    x = await _ol(db, fid, qulf=True)
    x.parol_hash = parol_hash(body.yangi_parol)
    x.xato_urinishlar = 0
    x.bloklangan_gacha = None
    await _sessiyalarni_yop(db, x.id)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/{fid}/bloklash", response_model=FoydalanuvchiOut)
async def bloklash(
    fid: int,
    men: Foydalanuvchi = Depends(faqat_bos),
    db: AsyncSession = Depends(get_db),
):
    """faol = 0. Darhol hamma qurilmalardan chiqarib yuboriladi."""
    if fid == men.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ўзингизни блоклай олмайсиз")
    x = await _ol(db, fid, qulf=True)
    if await _oxirgi_bosmi(db, x):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Охирги босни блоклаб бўлмайди")
    x.faol = False
    await _sessiyalarni_yop(db, x.id)
    await db.commit()
    await db.refresh(x)
    return x


@router.put("/{fid}/faollashtirish", response_model=FoydalanuvchiOut)
async def faollashtirish(
    fid: int,
    _: Foydalanuvchi = Depends(faqat_bos),
    db: AsyncSession = Depends(get_db),
):
    """Bloklangan foydalanuvchini qayta faollashtirish (xato urinishlar bloki ham olinadi)."""
    x = await _ol(db, fid, qulf=True)
    x.faol = True
    x.xato_urinishlar = 0
    x.bloklangan_gacha = None
    await db.commit()
    await db.refresh(x)
    return x


@router.put("/{fid}/chiqarish", status_code=status.HTTP_204_NO_CONTENT)
async def majburan_chiqarish(
    fid: int,
    _: Foydalanuvchi = Depends(faqat_bos),
    db: AsyncSession = Depends(get_db),
):
    """Telefon yo'qolsa: foydalanuvchini hamma qurilmalardan chiqarib yuborish."""
    await _ol(db, fid)
    await _sessiyalarni_yop(db, fid)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- Boshqaruvchiga bo'lim biriktirish ----------

@router.get("/{fid}/bolimlar", response_model=list[int])
async def biriktirilgan_bolimlar(
    fid: int,
    men: Foydalanuvchi = Depends(rol_kerak(Rol.bos, Rol.admin, Rol.boshqaruvchi)),
    db: AsyncSession = Depends(get_db),
):
    """Bos va admin istalgan boshqaruvchinikini, boshqaruvchi faqat o'zinikini ko'radi."""
    if men.rol not in NAZORATCHILAR and men.id != fid:
        raise _TOPILMADI
    x = await _ol(db, fid)
    return sorted(await ruxsatli_bolimlar(db, x) or []) if x.rol == Rol.boshqaruvchi else []


@router.put("/{fid}/bolimlar", response_model=list[int])
async def bolim_biriktirish(
    fid: int,
    body: BolimlarBiriktirish,
    _: Foydalanuvchi = Depends(faqat_bos),
    db: AsyncSession = Depends(get_db),
):
    """Ro'yxat to'liq almashtiriladi: [1, 3] yuborilsa, faqat 1 va 3-bo'limlar qoladi."""
    x = await _ol(db, fid, qulf=True)
    if x.rol != Rol.boshqaruvchi:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Бўлим фақат бошқарувчига бириктирилади")

    idlar = set(body.bolim_idlar)
    if idlar:
        bor = set(
            (await db.execute(select(Bolim.id).where(Bolim.id.in_(idlar), Bolim.faol.is_(True)))).scalars()
        )
        if yoq := idlar - bor:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Бундай фаол бўлимлар йўқ: {sorted(yoq)}")

    await db.execute(delete(BoshqaruvchiBolim).where(BoshqaruvchiBolim.boshqaruvchi_id == x.id))
    db.add_all(BoshqaruvchiBolim(boshqaruvchi_id=x.id, bolim_id=b) for b in idlar)
    await db.commit()
    return sorted(idlar)
