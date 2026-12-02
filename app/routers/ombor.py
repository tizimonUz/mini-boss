"""Mato ombori ("Мато келди" ekrani): matolar, yetkazib beruvchilar, kirim, bichuvga, brak, inventarizatsiya.

Ruxsatlar (ruxsatlar_fastapi.md 4.5). `admin` (asosiy boshqaruvchi) — boshqaruvchi qila oladigan hamma narsa,
ustiga hamma harakatlarni ko'radi va tuzatadi (istalgan sana). Jadvaldagi "admin" ustuni = boshqaruvchi:
| Amal                                          | bos | admin                                      | sotuvchi, tikuvchi |
|-----------------------------------------------|-----|--------------------------------------------|--------------------|
| Matolar ro'yxati, mato qoldig'i               | ✅  | ✅                                         | ❌                 |
| Yangi mato turi                               | ✅  | ✅                                         | ❌                 |
| Matoni tahrirlash / o'chirish                 | ✅  | ❌                                         | ❌                 |
| Mato kirimi, bichuvga berish, brak            | ✅  | ✅ (faqat bugungi sana bilan)              | ❌                 |
| Inventarizatsiya (tuzatish)                   | ✅  | ❌                                         | ❌                 |
| Harakatlar tarixi                             | ✅ hammasi | faqat o'zi yozganlari               | ❌                 |
| Harakatni tahrirlash / o'chirish              | ✅  | faqat o'zi yozgan va bugungi               | ❌                 |
| Yetkazib beruvchilar: ko'rish, qo'shish       | ✅  | ✅                                         | ❌                 |
| Yetkazib beruvchini tahrirlash / o'chirish    | ✅  | ❌                                         | ❌                 |

Qoida: bichuvga yoki brak miqdori ombordagi qoldiqdan ko'p bo'lsa → 400. Tekshiruv va yozish bitta tranzaksiyada,
mato qatori `FOR UPDATE` bilan qulflanadi (bir vaqtda ikki kishi oxirgi matoni bera olmaydi).
"""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Foydalanuvchi, Mato, MatoHarakati, Rang, YetkazibBeruvchi
from app.models.enums import NAZORATCHILAR, HarakatTuri, Rol
from app.schemas.mato_harakatlari import HarakatOut, HarakatUpdate, MatoChiqim, MatoKirim, MatoTuzatish
from app.schemas.matolar import MatoCreate, MatoOut, MatoQoldiqOut, MatoUpdate
from app.schemas.yetkazib_beruvchilar import YetkazibBeruvchiCreate, YetkazibBeruvchiOut, YetkazibBeruvchiUpdate
from app.services.buyurtma import buyurtma_tekshir
from app.services.mato import qoldiq_royxati, qoldiqni_tekshir, tasir
from app.services.rasm import rasm_ochir
from app.utils.deps import eng_erta_sana, rol_kerak
from app.utils.security import bugun, hozir
from app.utils.tekshir import faol_bormi

router = APIRouter(tags=["Mato ombori"])

omborchi = rol_kerak(Rol.bos, Rol.admin, Rol.boshqaruvchi)
faqat_bos = rol_kerak(Rol.bos)


async def _saqla(db: AsyncSession, xabar: str) -> None:
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, xabar)


def _yangila(obj, data: dict, majburiy: tuple[str, ...]) -> None:
    for k, v in data.items():
        if v is None and k in majburiy:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"'{k}' бўш бўлиши мумкин эмас")
        setattr(obj, k, v)


# =====================================================================
# Matolar
# =====================================================================

@router.get("/matolar", response_model=list[MatoOut])
async def matolar(faqat_faol: bool = True, _: Foydalanuvchi = Depends(omborchi), db: AsyncSession = Depends(get_db)):
    q = select(Mato).order_by(Mato.nomi)
    if faqat_faol:
        q = q.where(Mato.faol.is_(True))
    return (await db.execute(q)).scalars().all()


@router.post("/matolar", response_model=MatoOut, status_code=status.HTTP_201_CREATED)
async def mato_qoshish(body: MatoCreate, _: Foydalanuvchi = Depends(omborchi), db: AsyncSession = Depends(get_db)):
    await faol_bormi(db, Rang, body.rang_id, "ранг")
    x = Mato(**body.model_dump())
    db.add(x)
    await _saqla(db, "Бу номли мато аллақачон бор")
    await db.refresh(x)
    return x


@router.put("/matolar/{mid}", response_model=MatoOut)
async def mato_ozgartirish(mid: int, body: MatoUpdate, _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    x = await db.get(Mato, mid)
    if x is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Мато топилмади")
    data = body.model_dump(exclude_unset=True)
    if data.get("rang_id") is not None:
        await faol_bormi(db, Rang, data["rang_id"], "ранг")
    _yangila(x, data, ("nomi", "olchov", "faol"))
    await _saqla(db, "Бу номли мато аллақачон бор")
    await db.refresh(x)
    return x


@router.delete("/matolar/{mid}", status_code=status.HTTP_204_NO_CONTENT)
async def mato_ochirish(mid: int, _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    """Harakati bo'lmagan matogina o'chadi. Aks holda → 409, o'rniga `faol = false` qilinadi."""
    x = await db.get(Mato, mid)
    if x is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Мато топилмади")
    rasm = x.rasm
    await db.delete(x)
    await _saqla(db, "Бу мато ишлатилган (кирим ёки чиқим бор). Ўчириш ўрнига нофаол қилинг")
    rasm_ochir(rasm)  # yozuv o'chdi: rasm fayli ham diskda qolmasin
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/ombor/mato-qoldigi", response_model=list[MatoQoldiqOut])
async def mato_qoldigi(faqat_bori: bool = False, _: Foydalanuvchi = Depends(omborchi), db: AsyncSession = Depends(get_db)):
    """"Омборда бор: Футер 3-ип 340 кг"."""
    return await qoldiq_royxati(db, faqat_bori)


# =====================================================================
# Yetkazib beruvchilar
# =====================================================================

@router.get("/yetkazib-beruvchilar", response_model=list[YetkazibBeruvchiOut])
async def yetkazuvchilar(faqat_faol: bool = True, _: Foydalanuvchi = Depends(omborchi), db: AsyncSession = Depends(get_db)):
    q = select(YetkazibBeruvchi).order_by(YetkazibBeruvchi.nomi)
    if faqat_faol:
        q = q.where(YetkazibBeruvchi.faol.is_(True))
    return (await db.execute(q)).scalars().all()


@router.post("/yetkazib-beruvchilar", response_model=YetkazibBeruvchiOut, status_code=status.HTTP_201_CREATED)
async def yetkazuvchi_qoshish(body: YetkazibBeruvchiCreate, _: Foydalanuvchi = Depends(omborchi), db: AsyncSession = Depends(get_db)):
    x = YetkazibBeruvchi(**body.model_dump())
    db.add(x)
    await _saqla(db, "Бу номли етказиб берувчи аллақачон бор")
    await db.refresh(x)
    return x


@router.put("/yetkazib-beruvchilar/{yid}", response_model=YetkazibBeruvchiOut)
async def yetkazuvchi_ozgartirish(yid: int, body: YetkazibBeruvchiUpdate, _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    x = await db.get(YetkazibBeruvchi, yid)
    if x is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Етказиб берувчи топилмади")
    _yangila(x, body.model_dump(exclude_unset=True), ("nomi", "faol"))
    await _saqla(db, "Бу номли етказиб берувчи аллақачон бор")
    await db.refresh(x)
    return x


@router.delete("/yetkazib-beruvchilar/{yid}", status_code=status.HTTP_204_NO_CONTENT)
async def yetkazuvchi_ochirish(yid: int, _: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    x = await db.get(YetkazibBeruvchi, yid)
    if x is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Етказиб берувчи топилмади")
    await db.delete(x)
    await _saqla(db, "Бу етказиб берувчидан мато олинган. Ўчириш ўрнига нофаол қилинг")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# =====================================================================
# Harakatlar: kirim, bichuvga, brak, tuzatish
# =====================================================================

def _sana(f: Foydalanuvchi, sana: date | None, db: AsyncSession) -> date:
    sana = sana or bugun()
    if f.rol not in NAZORATCHILAR and sana < eng_erta_sana(db):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Фақат бугунги сана билан ёзилади")
    if sana > bugun():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Келажак санага ёзиб бўлмайди")
    return sana


async def _takrormi(db: AsyncSession, uuid_, f: Foydalanuvchi) -> MatoHarakati | None:
    """Offline navbatdan qayta yuborilgan so'rov: ikkinchi marta yozilmaydi."""
    if not uuid_:
        return None
    bor = (await db.execute(select(MatoHarakati).where(MatoHarakati.uuid == str(uuid_)))).scalar_one_or_none()
    if bor and bor.yaratgan_id != f.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Бу uuid бошқа ёзувга тегишли")
    return bor


async def _yoz(db: AsyncSession, h: MatoHarakati) -> MatoHarakati:
    db.add(h)
    await _saqla(db, "Ёзувни сақлаб бўлмади, қайта уриниб кўринг")
    await db.refresh(h)
    return h


@router.post("/ombor/mato-kirim", response_model=HarakatOut, status_code=status.HTTP_201_CREATED)
async def mato_kirim(body: MatoKirim, f: Foydalanuvchi = Depends(omborchi), db: AsyncSession = Depends(get_db)):
    """"Мато келди". Jami summani (miqdor × narx) baza o'zi hisoblaydi."""
    sana = _sana(f, body.sana, db)
    if bor := await _takrormi(db, body.uuid, f):
        return bor
    await faol_bormi(db, Mato, body.mato_id, "мато")
    await faol_bormi(db, YetkazibBeruvchi, body.yetkazuvchi_id, "етказиб берувчи")
    await buyurtma_tekshir(db, body.buyurtma_id)
    return await _yoz(db, MatoHarakati(
        mato_id=body.mato_id, harakat_turi=HarakatTuri.kirim, miqdor=body.miqdor, narx=body.narx,
        yetkazuvchi_id=body.yetkazuvchi_id, buyurtma_id=body.buyurtma_id, sana=sana, yaratgan_id=f.id, izoh=body.izoh,
        **({"uuid": str(body.uuid)} if body.uuid else {}),
    ))


async def _chiqim(body: MatoChiqim, turi: HarakatTuri, f: Foydalanuvchi, db: AsyncSession) -> MatoHarakati:
    sana = _sana(f, body.sana, db)
    if bor := await _takrormi(db, body.uuid, f):
        return bor
    await faol_bormi(db, Mato, body.mato_id, "мато")
    await buyurtma_tekshir(db, body.buyurtma_id)
    await qoldiqni_tekshir(db, body.mato_id, -body.miqdor)
    return await _yoz(db, MatoHarakati(
        mato_id=body.mato_id, harakat_turi=turi, miqdor=body.miqdor, buyurtma_id=body.buyurtma_id,
        sana=sana, yaratgan_id=f.id, izoh=body.izoh,
        **({"uuid": str(body.uuid)} if body.uuid else {}),
    ))


@router.post("/ombor/bichuvga", response_model=HarakatOut, status_code=status.HTTP_201_CREATED)
async def bichuvga(body: MatoChiqim, f: Foydalanuvchi = Depends(omborchi), db: AsyncSession = Depends(get_db)):
    """Bichuv bo'limiga mato berish."""
    return await _chiqim(body, HarakatTuri.bichuvga, f, db)


@router.post("/ombor/brak", response_model=HarakatOut, status_code=status.HTTP_201_CREATED)
async def brak(body: MatoChiqim, f: Foydalanuvchi = Depends(omborchi), db: AsyncSession = Depends(get_db)):
    """"Брак ёзиш"."""
    return await _chiqim(body, HarakatTuri.brak, f, db)


@router.post("/ombor/tuzatish", response_model=HarakatOut, status_code=status.HTTP_201_CREATED)
async def tuzatish(body: MatoTuzatish, f: Foydalanuvchi = Depends(faqat_bos), db: AsyncSession = Depends(get_db)):
    """Inventarizatsiya: bos sanab chiqqan haqiqiy qoldiqni kiritadi, farq (kamomad yoki ortiqcha) yoziladi."""
    await faol_bormi(db, Mato, body.mato_id, "мато")
    bor = await qoldiqni_tekshir(db, body.mato_id, body.haqiqiy_qoldiq)  # qulflash uchun
    farq = body.haqiqiy_qoldiq - bor
    if farq == 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Қолдиқ тўғри, тузатиш керак эмас")
    return await _yoz(db, MatoHarakati(
        mato_id=body.mato_id, harakat_turi=HarakatTuri.tuzatish, miqdor=farq,
        sana=bugun(), yaratgan_id=f.id, izoh=body.izoh,
    ))


@router.get("/ombor/mato-harakatlari", response_model=list[HarakatOut])
async def harakatlar(
    mato_id: int | None = None,
    harakat_turi: HarakatTuri | None = None,
    dan: date | None = None,
    gacha: date | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    f: Foydalanuvchi = Depends(omborchi),
    db: AsyncSession = Depends(get_db),
):
    """bos, admin: hammasi; boshqaruvchi: faqat o'zi yozganlari."""
    q = select(MatoHarakati).where(MatoHarakati.ochirilgan.is_(None)).order_by(MatoHarakati.id.desc()).limit(limit)
    if f.rol not in NAZORATCHILAR:
        q = q.where(MatoHarakati.yaratgan_id == f.id)
    if mato_id:
        q = q.where(MatoHarakati.mato_id == mato_id)
    if harakat_turi:
        q = q.where(MatoHarakati.harakat_turi == harakat_turi)
    if dan:
        q = q.where(MatoHarakati.sana >= dan)
    if gacha:
        q = q.where(MatoHarakati.sana <= gacha)
    return (await db.execute(q)).scalars().all()


async def _harakatni_ol(db: AsyncSession, hid: int, f: Foydalanuvchi) -> MatoHarakati:
    h = (
        await db.execute(
            select(MatoHarakati).where(MatoHarakati.id == hid, MatoHarakati.ochirilgan.is_(None)).with_for_update()
        )
    ).scalar_one_or_none()
    if h is None or (f.rol not in NAZORATCHILAR and h.yaratgan_id != f.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ёзув топилмади")
    if f.rol not in NAZORATCHILAR and h.sana < eng_erta_sana(db):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Фақат бугунги ёзувни ўзгартириш мумкин. Бошқасини бос тузатади")
    if f.rol != Rol.bos and h.harakat_turi == HarakatTuri.tuzatish:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Инвентаризацияни фақат бос ўзгартиради")
    return h


@router.put("/ombor/mato-harakatlari/{hid}", response_model=HarakatOut)
async def harakat_ozgartirish(hid: int, body: HarakatUpdate, f: Foydalanuvchi = Depends(omborchi), db: AsyncSession = Depends(get_db)):
    h = await _harakatni_ol(db, hid, f)
    data = body.model_dump(exclude_unset=True)
    if data.get("miqdor", 1) is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "'miqdor' бўш бўлиши мумкин эмас")
    if h.harakat_turi != HarakatTuri.kirim and ({"narx", "yetkazuvchi_id"} & data.keys()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Нарх ва етказиб берувчи фақат киримда бўлади")
    if h.harakat_turi == HarakatTuri.tuzatish and "miqdor" in data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Тузатишнинг миқдори ўзгармайди: уни ўчириб, қайта инвентаризация қилинг")
    if data.get("yetkazuvchi_id") is not None:
        await faol_bormi(db, YetkazibBeruvchi, data["yetkazuvchi_id"], "етказиб берувчи")
    if "miqdor" in data:
        ozgarish = tasir(h.harakat_turi, data["miqdor"]) - tasir(h.harakat_turi, h.miqdor)
        await qoldiqni_tekshir(db, h.mato_id, ozgarish)
    for k, v in data.items():
        setattr(h, k, v)
    await db.commit()
    await db.refresh(h)
    return h


@router.delete("/ombor/mato-harakatlari/{hid}", status_code=status.HTTP_204_NO_CONTENT)
async def harakat_ochirish(hid: int, f: Foydalanuvchi = Depends(omborchi), db: AsyncSession = Depends(get_db)):
    """Yozuv o'chmaydi, `ochirilgan` belgilanadi. Kirimni o'chirish qoldiqni manfiyga tushirsa → 400."""
    h = await _harakatni_ol(db, hid, f)
    await qoldiqni_tekshir(db, h.mato_id, -tasir(h.harakat_turi, h.miqdor))
    h.ochirilgan = hozir()
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
