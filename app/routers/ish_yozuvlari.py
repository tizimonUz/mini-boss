"""Ish yozish ("Иш ёзиш", "Бўлим ичи" ekranlari) va ishbay narxlar.

Ruxsatlar (ruxsatlar_fastapi.md 4.3; 2026-12-02 tuzilmasi: admin = asosiy boshqaruvchi, boshqaruvchi = oddiy):
| Amal                             | bos, admin                           | boshqaruvchi                             | sotuvchi |
|----------------------------------|--------------------------------------|------------------------------------------|----------|
| Ish yozish                       | ✅ istalgan bo'lim, istalgan sana     | ✅ faqat o'z bo'limlariga, faqat bugunga  | ❌       |
| Ish yozuvlarini ko'rish          | ✅ hammasi, narx va summa bilan       | o'z bo'limlarinikini, narxsiz            | ❌       |
| Tahrirlash / o'chirish           | ✅ hammasini (kim yozgan bo'lsa ham)  | faqat o'zi yozgan va bugungi             | ❌       |
| Kim qancha yozdi (kunlik)        | ✅                                   | ❌ (o'ziniki: /bugun-yozganlarim)         | ❌       |
| Ishbay narxlarni ko'rish         | ✅                                   | ❌                                       | ❌       |
| Ishbay narx qo'yish/o'zgartirish | faqat bos                            | ❌                                       | ❌       |
Tikuvchi ilovaga kirmaydi. Yopilgan oylik davridagi yozuvni hech kim o'zgartira olmaydi.

- `narx` ni klient yubormaydi: server ishbay_narxlar jadvalidan o'zi topadi. Boshqaruvchi narxni ko'rmaydi.
- `yozgan_id` ni server qo'yadi (token egasi).
- Yakuniy bosqich bo'limidagi yozuvlar tayyor mahsulot omboriga kirim bo'ladi (sotuv shundan sotadi).
"""
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Bolim, Foydalanuvchi, IshbayNarx, IshYozuvi, MahsulotTuri, Model, Rang, Razmer
from app.models.enums import NAZORATCHILAR, BuyurtmaHolat, Rol
from app.schemas.ish_yozuvlari import (
    BolimBugun,
    BugungiYozganlarim,
    IshchiDona,
    YozuvchiKunlik,
    IshYozuviBosOut,
    IshYozuviCreate,
    IshYozuviOut,
    IshYozuviUpdate,
)
from app.schemas.ishbay_narxlar import IshbayNarxCreate, IshbayNarxNatija, IshbayNarxOut, IshbayNarxUpdate
from app.services.buyurtma import buyurtma_tekshir
from app.services.ombor import Mahsulot, kirimni_kamaytirish_mumkinmi
from app.services.oylik import yopiq_davr_tekshir, yopiq_davrda_emas
from app.utils.deps import eng_erta_sana, joriy_foydalanuvchi, rol_kerak, ruxsatli_bolimlar
from app.utils.security import bugun, hozir
from app.utils.tekshir import faol_bormi

router = APIRouter(tags=["Ish yozish"])

yozuvchi = rol_kerak(Rol.bos, Rol.admin, Rol.boshqaruvchi)
koruvchi = yozuvchi
nazoratchi = rol_kerak(*NAZORATCHILAR)
faqat_bos = rol_kerak(Rol.bos)

_YOZUV_YOQ = HTTPException(status.HTTP_404_NOT_FOUND, "Иш ёзуви топилмади")


# =====================================================================
# Yordamchilar
# =====================================================================

def _chiqar(y: IshYozuvi, f: Foydalanuvchi) -> IshYozuviOut:
    """Bos va adminga narx va summa bilan, boshqaruvchiga narxsiz."""
    return IshYozuviBosOut.model_validate(y) if f.rol in NAZORATCHILAR else IshYozuviOut.model_validate(y)


async def _ishbay_narx(db: AsyncSession, model_id: int, tur_id: int, bolim_id: int, sana: date) -> Decimal:
    """Shu sanada amalda bo'lgan narx. Bos hali narx belgilamagan bo'lsa → 0.
    0 so'mli yozuvlar bos shu mahsulotga narx qo'yganda avtomatik yangilanadi."""
    narx = await db.scalar(
        select(IshbayNarx.narx)
        .where(
            IshbayNarx.model_id == model_id,
            IshbayNarx.tur_id == tur_id,
            IshbayNarx.bolim_id == bolim_id,
            IshbayNarx.amal_boshi <= sana,
            (IshbayNarx.amal_oxiri.is_(None)) | (IshbayNarx.amal_oxiri >= sana),
        )
        .order_by(IshbayNarx.amal_boshi.desc())
        .limit(1)
    )
    return narx if narx is not None else Decimal("0")


async def _tikuvchi_tekshir(db: AsyncSession, ishchi_id: int) -> None:
    x = await db.get(Foydalanuvchi, ishchi_id)
    if x is None or x.rol != Rol.tikuvchi or not x.faol:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Бундай фаол тикувчи йўқ")


async def _yakuniymi(db: AsyncSession, bolim_id: int) -> bool:
    b = await db.get(Bolim, bolim_id)
    return bool(b and b.yakuniy_bosqich)


async def _korinadigan(db: AsyncSession, f: Foydalanuvchi):
    """Foydalanuvchi ko'ra oladigan yozuvlar uchun shart."""
    if f.rol == Rol.tikuvchi:
        return IshYozuvi.ishchi_id == f.id
    ruxsat = await ruxsatli_bolimlar(db, f)
    if ruxsat is None:  # bos, admin
        return None
    return IshYozuvi.bolim_id.in_(ruxsat)


async def _yozuvni_ol(db: AsyncSession, yid: int, f: Foydalanuvchi, tahrir: bool = False) -> IshYozuvi:
    q = select(IshYozuvi).where(IshYozuvi.id == yid, IshYozuvi.ochirilgan.is_(None))
    shart = await _korinadigan(db, f)
    if shart is not None:
        q = q.where(shart)
    if tahrir:
        q = q.with_for_update()
    y = (await db.execute(q)).scalar_one_or_none()
    if y is None:
        raise _YOZUV_YOQ  # begona yozuv: borligini ham oshkor qilmaymiz
    if tahrir and f.rol not in NAZORATCHILAR:
        if y.yozgan_id != f.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Фақат ўзингиз ёзган ёзувни ўзгартира оласиз")
        if y.sana < eng_erta_sana(db):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Фақат бугунги ёзувни ўзгартириш мумкин. Бошқасини бос тузатади")
    if tahrir:
        # Yozuv tushgan oylik davri yopiq bo'lsa, hech kim (bos ham) o'zgartira olmaydi
        await yopiq_davr_tekshir(db, y.sana)
    return y


# =====================================================================
# Ish yozuvlari
# =====================================================================

@router.post(
    "/ish-yozuvlari",
    response_model=None,
    status_code=status.HTTP_201_CREATED,
    responses={201: {"model": IshYozuviBosOut, "description": "bos, admin: narx bilan; boshqaruvchi: narxsiz (IshYozuviOut)"}},
)
async def ish_yozish(
    body: IshYozuviCreate,
    f: Foydalanuvchi = Depends(yozuvchi),
    db: AsyncSession = Depends(get_db),
) -> IshYozuviOut:
    sana = body.sana or bugun()
    if f.rol not in NAZORATCHILAR and sana < eng_erta_sana(db):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Фақат бугунги иш ёзилади")
    if sana > bugun():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Келажак санага иш ёзиб бўлмайди")

    # Takroriy so'rov (offline navbatdan qayta yuborilgan): ikkinchi marta yozilmaydi
    if body.uuid:
        bor = (await db.execute(select(IshYozuvi).where(IshYozuvi.uuid == str(body.uuid)))).scalar_one_or_none()
        if bor:
            if bor.yozgan_id != f.id:
                raise HTTPException(status.HTTP_409_CONFLICT, "Бу uuid бошқа ёзувга тегишли")
            return _chiqar(bor, f)

    ruxsat = await ruxsatli_bolimlar(db, f)
    if ruxsat is not None and body.bolim_id not in ruxsat:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Бу бўлимга ёзишга рухсат йўқ")
    await faol_bormi(db, Bolim, body.bolim_id, "бўлим")
    await _tikuvchi_tekshir(db, body.ishchi_id)
    await faol_bormi(db, Model, body.model_id, "модел")
    await faol_bormi(db, MahsulotTuri, body.tur_id, "тур")
    await faol_bormi(db, Rang, body.rang_id, "ранг")
    await faol_bormi(db, Razmer, body.razmer_id, "размер")
    await yopiq_davr_tekshir(db, sana)
    buyurtma = await buyurtma_tekshir(db, body.buyurtma_id, body.model_id)
    if buyurtma is not None and buyurtma.holat == BuyurtmaHolat.yangi:
        buyurtma.holat = BuyurtmaHolat.jarayonda  # birinchi ish tushdi: buyurtma boshlandi

    y = IshYozuvi(
        sana=sana,
        ishchi_id=body.ishchi_id,
        bolim_id=body.bolim_id,
        buyurtma_id=body.buyurtma_id,
        model_id=body.model_id,
        tur_id=body.tur_id,
        rang_id=body.rang_id,
        razmer_id=body.razmer_id,
        soni=body.soni,
        narx=await _ishbay_narx(db, body.model_id, body.tur_id, body.bolim_id, sana),
        yozgan_id=f.id,  # klient emas, server qo'yadi
        izoh=body.izoh,
        **({"uuid": str(body.uuid)} if body.uuid else {}),
    )
    db.add(y)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Ёзувни сақлаб бўлмади, қайта уриниб кўринг")
    await db.refresh(y)
    return _chiqar(y, f)


@router.get("/ish-yozuvlari", response_model=None, responses={200: {"model": list[IshYozuviBosOut]}})
async def ish_yozuvlari(
    sana: date | None = None,
    dan: date | None = None,
    gacha: date | None = None,
    bolim_id: int | None = None,
    ishchi_id: int | None = None,
    yozgan_id: int | None = Query(default=None, description="Kim yozgan (admin: boshqaruvchi ishini tekshirish uchun)"),
    limit: int = Query(default=500, ge=1, le=2000),
    f: Foydalanuvchi = Depends(koruvchi),
    db: AsyncSession = Depends(get_db),
) -> list[IshYozuviOut]:
    """bos, admin: hammasi (narx bilan); boshqaruvchi: o'z bo'limlari (narxsiz)."""
    q = select(IshYozuvi).where(IshYozuvi.ochirilgan.is_(None)).order_by(IshYozuvi.id.desc()).limit(limit)
    shart = await _korinadigan(db, f)
    if shart is not None:
        q = q.where(shart)
    if sana:
        q = q.where(IshYozuvi.sana == sana)
    if dan:
        q = q.where(IshYozuvi.sana >= dan)
    if gacha:
        q = q.where(IshYozuvi.sana <= gacha)
    if bolim_id:
        q = q.where(IshYozuvi.bolim_id == bolim_id)
    if ishchi_id:
        q = q.where(IshYozuvi.ishchi_id == ishchi_id)
    if yozgan_id:
        q = q.where(IshYozuvi.yozgan_id == yozgan_id)
    return [_chiqar(y, f) for y in (await db.execute(q)).scalars()]


@router.get("/ish-yozuvlari/bugun-yozganlarim", response_model=BugungiYozganlarim)
async def bugun_yozganlarim(f: Foydalanuvchi = Depends(yozuvchi), db: AsyncSession = Depends(get_db)):
    """Admin bosh sahifasi: "Бугун ёзганларим: 6 ёзув · 180 дона"."""
    b = bugun()
    rows = (
        await db.execute(
            select(IshYozuvi)
            .where(IshYozuvi.yozgan_id == f.id, IshYozuvi.sana == b, IshYozuvi.ochirilgan.is_(None))
            .order_by(IshYozuvi.id.desc())
        )
    ).scalars().all()
    return BugungiYozganlarim(
        sana=b,
        yozuvlar_soni=len(rows),
        jami_dona=sum(y.soni for y in rows),
        yozuvlar=[IshYozuviOut.model_validate(y) for y in rows],
    )


@router.get("/ish-yozuvlari/yozuvchilar", response_model=list[YozuvchiKunlik])
async def yozuvchilar_kunlik(
    sana: date | None = None,
    _: Foydalanuvchi = Depends(nazoratchi),
    db: AsyncSession = Depends(get_db),
):
    """Asosiy boshqaruvchi (admin) va bos: boshqaruvchilar shu kuni qancha ish yozgani.
    Hech narsa yozmagan faol boshqaruvchilar ham 0 bilan chiqadi. Batafsil: GET /ish-yozuvlari?sana=..&yozgan_id=.."""
    sana = sana or bugun()
    rows = await db.execute(
        select(IshYozuvi.yozgan_id, func.count(), func.sum(IshYozuvi.soni), func.sum(IshYozuvi.summa))
        .where(IshYozuvi.sana == sana, IshYozuvi.ochirilgan.is_(None))
        .group_by(IshYozuvi.yozgan_id)
    )
    yozgan = {yid: (soni, int(dona or 0), summa or Decimal("0")) for yid, soni, dona, summa in rows.all()}
    odamlar = (
        await db.execute(
            select(Foydalanuvchi).where(
                Foydalanuvchi.id.in_(yozgan or {-1})
                | ((Foydalanuvchi.rol == Rol.boshqaruvchi) & Foydalanuvchi.faol.is_(True))
            )
        )
    ).scalars().all()
    bosh = (0, 0, Decimal("0"))
    natija = [
        YozuvchiKunlik(
            yozgan_id=x.id, fio=x.fio, rol=x.rol.value,
            yozuvlar_soni=yozgan.get(x.id, bosh)[0],
            jami_dona=yozgan.get(x.id, bosh)[1],
            jami_summa=yozgan.get(x.id, bosh)[2],
        )
        for x in odamlar
    ]
    return sorted(natija, key=lambda r: (-r.jami_dona, r.fio))


@router.get("/ish-yozuvlari/{yid}", response_model=None, responses={200: {"model": IshYozuviBosOut}})
async def ish_yozuvi(yid: int, f: Foydalanuvchi = Depends(koruvchi), db: AsyncSession = Depends(get_db)) -> IshYozuviOut:
    return _chiqar(await _yozuvni_ol(db, yid, f), f)


@router.put("/ish-yozuvlari/{yid}", response_model=None, responses={200: {"model": IshYozuviBosOut}})
async def ish_yozuvini_ozgartirish(
    yid: int,
    body: IshYozuviUpdate,
    f: Foydalanuvchi = Depends(yozuvchi),
    db: AsyncSession = Depends(get_db),
) -> IshYozuviOut:
    data = body.model_dump(exclude_unset=True)
    for k in ("ishchi_id", "soni"):
        if k in data and data[k] is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"'{k}' бўш бўлиши мумкин эмас")

    y = await _yozuvni_ol(db, yid, f, tahrir=True)
    if "ishchi_id" in data:
        await _tikuvchi_tekshir(db, data["ishchi_id"])
    if "soni" in data and data["soni"] < y.soni and await _yakuniymi(db, y.bolim_id):
        await kirimni_kamaytirish_mumkinmi(db, Mahsulot(y.model_id, y.tur_id, y.rang_id, y.razmer_id), y.soni - data["soni"])

    for k, v in data.items():
        setattr(y, k, v)
    await db.commit()
    await db.refresh(y)
    return _chiqar(y, f)


@router.delete("/ish-yozuvlari/{yid}", status_code=status.HTTP_204_NO_CONTENT)
async def ish_yozuvini_ochirish(yid: int, f: Foydalanuvchi = Depends(yozuvchi), db: AsyncSession = Depends(get_db)):
    """Yozuv bazadan o'chmaydi, `ochirilgan` belgilanadi (tarix va oylik hisobi uchun)."""
    y = await _yozuvni_ol(db, yid, f, tahrir=True)
    if await _yakuniymi(db, y.bolim_id):
        await kirimni_kamaytirish_mumkinmi(db, Mahsulot(y.model_id, y.tur_id, y.rang_id, y.razmer_id), y.soni)
    y.ochirilgan = hozir()
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/men/ish-yozuvlari", response_model=list[IshYozuviOut])
async def mening_ishlarim(
    dan: date | None = None,
    gacha: date | None = None,
    f: Foydalanuvchi = Depends(joriy_foydalanuvchi),
    db: AsyncSession = Depends(get_db),
):
    """Tikuvchi: o'zi tikkan ishlar (narx va summasiz). Davr berilmasa, oxirgi 30 kun."""
    dan = dan or bugun() - timedelta(days=30)
    q = (
        select(IshYozuvi)
        .where(IshYozuvi.ishchi_id == f.id, IshYozuvi.ochirilgan.is_(None), IshYozuvi.sana >= dan)
        .order_by(IshYozuvi.sana.desc(), IshYozuvi.id.desc())
    )
    if gacha:
        q = q.where(IshYozuvi.sana <= gacha)
    return (await db.execute(q)).scalars().all()


@router.get("/bolimlar/{bolim_id}/bugun", response_model=BolimBugun)
async def bolim_bugun(
    bolim_id: int,
    sana: date | None = None,
    f: Foydalanuvchi = Depends(yozuvchi),
    db: AsyncSession = Depends(get_db),
):
    """"Бўлим ичи": "Тикув бўлими: 150 дона · 5 та ишчи" va har bir ishchi qanchadan tikkani."""
    ruxsat = await ruxsatli_bolimlar(db, f)
    if ruxsat is not None and bolim_id not in ruxsat:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Бу бўлимга рухсат йўқ")
    b = await db.get(Bolim, bolim_id)
    if b is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Бўлим топилмади")
    sana = sana or bugun()
    rows = (
        await db.execute(
            select(Foydalanuvchi.id, Foydalanuvchi.fio, func.sum(IshYozuvi.soni))
            .join(Foydalanuvchi, Foydalanuvchi.id == IshYozuvi.ishchi_id)
            .where(IshYozuvi.bolim_id == bolim_id, IshYozuvi.sana == sana, IshYozuvi.ochirilgan.is_(None))
            .group_by(Foydalanuvchi.id, Foydalanuvchi.fio)
            .order_by(func.sum(IshYozuvi.soni).desc())
        )
    ).all()
    ishchilar = [IshchiDona(ishchi_id=i, fio=fio, dona=int(d)) for i, fio, d in rows]
    return BolimBugun(
        bolim_id=b.id,
        nomi=b.nomi,
        sana=sana,
        jami_dona=sum(x.dona for x in ishchilar),
        ishchilar_soni=len(ishchilar),
        ishchilar=ishchilar,
    )


# =====================================================================
# Ishbay narxlar (faqat bos)
# =====================================================================

@router.get("/ishbay-narxlar", response_model=list[IshbayNarxOut])
async def ishbay_narxlar(
    model_id: int | None = None,
    tur_id: int | None = None,
    bolim_id: int | None = None,
    faqat_amaldagi: bool = True,
    _: Foydalanuvchi = Depends(nazoratchi),
    db: AsyncSession = Depends(get_db),
):
    """Bos va admin ko'radi; qo'yish va o'zgartirish faqat bos."""
    q = select(IshbayNarx).order_by(IshbayNarx.model_id, IshbayNarx.tur_id, IshbayNarx.bolim_id, IshbayNarx.amal_boshi.desc())
    if model_id:
        q = q.where(IshbayNarx.model_id == model_id)
    if tur_id:
        q = q.where(IshbayNarx.tur_id == tur_id)
    if bolim_id:
        q = q.where(IshbayNarx.bolim_id == bolim_id)
    if faqat_amaldagi:
        q = q.where(IshbayNarx.amal_boshi <= bugun(), (IshbayNarx.amal_oxiri.is_(None)) | (IshbayNarx.amal_oxiri >= bugun()))
    return (await db.execute(q)).scalars().all()


@router.post("/ishbay-narxlar", response_model=IshbayNarxNatija, status_code=status.HTTP_201_CREATED)
async def ishbay_narx_qoshish(
    body: IshbayNarxCreate,
    f: Foydalanuvchi = Depends(faqat_bos),
    db: AsyncSession = Depends(get_db),
):
    """Yangi narx. Shu mahsulot+bo'lim uchun oldingi amaldagi narx avtomatik yopiladi (amal_oxiri = kecha).
    Narxi hali qo'yilmagan (0 so'm) ish yozuvlariga yangi narx avtomatik qo'llanadi."""
    await faol_bormi(db, Model, body.model_id, "модел")
    await faol_bormi(db, MahsulotTuri, body.tur_id, "тур")
    await faol_bormi(db, Bolim, body.bolim_id, "бўлим")
    boshi = body.amal_boshi or bugun()
    kalit = (
        IshbayNarx.model_id == body.model_id,
        IshbayNarx.tur_id == body.tur_id,
        IshbayNarx.bolim_id == body.bolim_id,
    )

    keyingi = await db.scalar(select(func.count()).where(*kalit, IshbayNarx.amal_boshi >= boshi))
    if keyingi:
        raise HTTPException(status.HTTP_409_CONFLICT, "Бу санадан ёки кейинроқ бошланадиган нарх аллақачон бор")

    # Oldingi amaldagi narxni yopish
    await db.execute(
        update(IshbayNarx)
        .where(*kalit, IshbayNarx.amal_boshi < boshi,
               (IshbayNarx.amal_oxiri.is_(None)) | (IshbayNarx.amal_oxiri >= boshi))
        .values(amal_oxiri=boshi - timedelta(days=1))
    )
    x = IshbayNarx(
        model_id=body.model_id, tur_id=body.tur_id, bolim_id=body.bolim_id,
        narx=body.narx, amal_boshi=boshi, yaratgan_id=f.id,
    )
    db.add(x)

    # Narxsiz yozilib qolgan ishlarga yangi narxni qo'llash
    natija = await db.execute(
        update(IshYozuvi)
        .where(
            IshYozuvi.model_id == body.model_id,
            IshYozuvi.tur_id == body.tur_id,
            IshYozuvi.bolim_id == body.bolim_id,
            IshYozuvi.sana >= boshi,
            IshYozuvi.narx == 0,
            IshYozuvi.ochirilgan.is_(None),
            yopiq_davrda_emas(IshYozuvi.sana),  # yopilgan oylik hisobiga tegilmaydi
        )
        .values(narx=body.narx)
    )
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Бу санадан нарх аллақачон бор")
    await db.refresh(x)
    return IshbayNarxNatija(**IshbayNarxOut.model_validate(x).model_dump(), yangilangan_yozuvlar=natija.rowcount)


@router.put("/ishbay-narxlar/{nid}", response_model=IshbayNarxOut)
async def ishbay_narx_ozgartirish(
    nid: int,
    body: IshbayNarxUpdate,
    _: Foydalanuvchi = Depends(faqat_bos),
    db: AsyncSession = Depends(get_db),
):
    """Xato kiritilgan narxni tuzatish. Diqqat: allaqachon yozilgan ish yozuvlarining narxi o'zgarmaydi."""
    x = await db.get(IshbayNarx, nid)
    if x is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Нарх топилмади")
    data = body.model_dump(exclude_unset=True)
    if "narx" in data and data["narx"] is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "'narx' бўш бўлиши мумкин эмас")
    for k, v in data.items():
        setattr(x, k, v)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Тугаш санаси бошланиш санасидан олдин бўлиши мумкин эмас")
    await db.refresh(x)
    return x
