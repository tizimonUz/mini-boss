"""Kirish (login), token yangilash, chiqish va o'z profili.

Xabarlar kirillchada, chunki Flutter ilova ularni foydalanuvchiga to'g'ridan-to'g'ri ko'rsatadi.
"""
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.database.config import settings
from app.models import Foydalanuvchi, KirishSessiyasi
from app.models.enums import KIRADIGAN_ROLLAR, AuditAmal
from app.schemas.foydalanuvchilar import FoydalanuvchiOut, ParolOzgartirish, ProfilOzgartirish
from app.services.audit import audit_yoz
from app.schemas.kirish_sessiyalari import KirishSorov, SessiyaOut, TokenJavob, YangilashSorov
from app.utils.deps import Joriy, joriy_foydalanuvchi, joriy_sessiya, kirish_limiti
from app.utils.security import (
    access_token_yarat,
    hozir,
    parol_hash,
    parol_tekshir,
    refresh_token_yarat,
    token_hash,
)

router = APIRouter(prefix="/auth", tags=["Kirish"])

# Telefon topilmasa ham, parol xato bo'lsa ham bir xil xabar: qaysi raqam bazada borligi oshkor bo'lmaydi
_XATO_LOGIN = HTTPException(status.HTTP_401_UNAUTHORIZED, "Телефон ёки парол нотўғри")


def _tokenlar(f: Foydalanuvchi, s: KirishSessiyasi, refresh: str) -> TokenJavob:
    return TokenJavob(
        access_token=access_token_yarat(f.id, f.rol.value, s.id),
        refresh_token=refresh,
        access_muddat_soniya=settings.ACCESS_MUDDAT_DAQIQA * 60,
        rol=f.rol,
    )


@router.post("/kirish", response_model=TokenJavob, dependencies=[Depends(kirish_limiti)])
async def kirish(body: KirishSorov, request: Request, db: AsyncSession = Depends(get_db)):
    # FOR UPDATE: bir vaqtda kelgan so'rovlar xato urinishlar hisobini buzmasligi uchun
    f = (
        await db.execute(
            select(Foydalanuvchi).where(Foydalanuvchi.telefon == body.telefon).with_for_update()
        )
    ).scalar_one_or_none()
    ip = request.client.host if request.client else None

    async def xato_yoz(fid: int | None, sabab: str) -> None:
        """Muvaffaqiyatsiz urinish jurnalga yoziladi (kim parol terib ko'rayotganini bos ko'rishi uchun)."""
        audit_yoz(db, AuditAmal.kirish_xato, fid, jadval="foydalanuvchilar", yozuv_id=fid,
                  yangi={"telefon": body.telefon, "sabab": sabab, "qurilma": body.qurilma}, ip=ip)
        await db.commit()

    if f is None or f.rol not in KIRADIGAN_ROLLAR or f.parol_hash is None:
        # Tikuvchi ilovaga kirmaydi: begona raqam kabi javob (kimning raqami ekani oshkor bo'lmaydi)
        parol_tekshir(body.parol, None)  # vaqtni tenglashtirish
        await xato_yoz(f.id if f else None, "telefon_topilmadi" if f is None else "kirish_huquqi_yoq")
        raise _XATO_LOGIN

    endi = hozir()
    fid = f.id  # rollback'dan keyin obyekt eskiradi, id'ni oldindan olib qo'yamiz
    if f.bloklangan_gacha and f.bloklangan_gacha > endi:
        qoldi = int((f.bloklangan_gacha - endi).total_seconds() // 60) + 1
        await db.rollback()
        await xato_yoz(fid, "vaqtincha_bloklangan")
        raise HTTPException(
            status.HTTP_423_LOCKED,
            f"Кўп марта нотўғри парол киритилди. {qoldi} дақиқадан кейин уриниб кўринг",
        )

    togri, yangi_hash = parol_tekshir(body.parol, f.parol_hash)
    if not togri:
        f.xato_urinishlar += 1
        sabab = "notogri_parol"
        if f.xato_urinishlar >= settings.MAX_XATO_URINISH:
            f.bloklangan_gacha = endi + timedelta(minutes=settings.BLOK_DAQIQA)
            f.xato_urinishlar = 0
            sabab = "notogri_parol_bloklandi"
        await xato_yoz(fid, sabab)
        raise _XATO_LOGIN

    # Parol to'g'ri. Bloklangan hisob haqida faqat parol to'g'ri bo'lganda aytamiz
    if not f.faol:
        await db.rollback()
        await xato_yoz(fid, "hisob_ochirilgan")
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Ҳисобингиз ўчирилган. Босга мурожаат қилинг")

    f.xato_urinishlar = 0
    f.bloklangan_gacha = None
    f.oxirgi_kirish = endi
    if yangi_hash:
        f.parol_hash = yangi_hash

    refresh = refresh_token_yarat()
    s = KirishSessiyasi(
        foydalanuvchi_id=f.id,
        token_hash=token_hash(refresh),
        qurilma=body.qurilma,
        ip_manzil=ip,
        tugash_vaqti=endi + timedelta(days=settings.REFRESH_MUDDAT_KUN),
    )
    db.add(s)
    await db.flush()  # s.id kerak (access token ichiga yoziladi)
    javob = _tokenlar(f, s, refresh)
    audit_yoz(db, AuditAmal.kirish, f.id, jadval="foydalanuvchilar", yozuv_id=f.id,
              yangi={"qurilma": body.qurilma, "sessiya_id": s.id}, ip=ip)
    await db.commit()
    return javob


@router.post("/yangilash", response_model=TokenJavob, dependencies=[Depends(kirish_limiti)])
async def yangilash(body: YangilashSorov, db: AsyncSession = Depends(get_db)):
    """Refresh token bilan yangi access token olish. Refresh token ham har safar almashtiriladi (rotation):
    eski token qayta ishlatilsa, u endi bazada yo'q va rad etiladi."""
    s = (
        await db.execute(
            select(KirishSessiyasi)
            .where(KirishSessiyasi.token_hash == token_hash(body.refresh_token))
            .with_for_update()
        )
    ).scalar_one_or_none()

    endi = hozir()
    if s is None or s.bekor_qilingan is not None or s.tugash_vaqti <= endi:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Сессия тугаган, қайта киринг")

    f = await db.get(Foydalanuvchi, s.foydalanuvchi_id)
    if f is None or not f.faol or f.rol not in KIRADIGAN_ROLLAR:
        s.bekor_qilingan = endi
        await db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Сессия тугаган, қайта киринг")

    refresh = refresh_token_yarat()
    s.token_hash = token_hash(refresh)
    s.tugash_vaqti = endi + timedelta(days=settings.REFRESH_MUDDAT_KUN)
    javob = _tokenlar(f, s, refresh)
    await db.commit()
    return javob


@router.post("/chiqish", status_code=status.HTTP_204_NO_CONTENT)
async def chiqish(j: Joriy = Depends(joriy_sessiya), db: AsyncSession = Depends(get_db)):
    """Joriy qurilmadan chiqish: sessiya bekor qilinadi, uning tokenlari darrov ishlamay qoladi."""
    await db.execute(
        update(KirishSessiyasi)
        .where(KirishSessiyasi.id == j.sessiya.id)
        .values(bekor_qilingan=hozir())
    )
    kontekst = db.sync_session.info.get("audit", {})
    audit_yoz(db, AuditAmal.chiqish, j.foydalanuvchi.id, jadval="foydalanuvchilar",
              yozuv_id=j.foydalanuvchi.id, yangi={"sessiya_id": j.sessiya.id}, ip=kontekst.get("ip"))
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/men", response_model=FoydalanuvchiOut)
async def men(f: Foydalanuvchi = Depends(joriy_foydalanuvchi)):
    """O'z profili va roli. Flutter shu rol bo'yicha qaysi bosh sahifani ochishni hal qiladi."""
    return f


@router.put("/men", response_model=FoydalanuvchiOut)
async def profil_ozgartir(
    body: ProfilOzgartirish,
    f: Foydalanuvchi = Depends(joriy_foydalanuvchi),
    db: AsyncSession = Depends(get_db),
):
    """Xodim o'z profilini o'zgartiradi: ko'rinadigan ism (fio), ism, familiya, tug'ilgan sana, manzil,
    qo'shimcha telefon (hammasi ixtiyoriy, null → tozalanadi).
    Telefon (login), rol, bo'lim, oylikni faqat bos o'zgartiradi (`PUT /foydalanuvchilar/{id}`).
    Profil rasmi: `PUT /auth/men/rasm`."""
    data = body.model_dump(exclude_unset=True)
    if "fio" in data and data["fio"] is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "'fio' бўш бўлиши мумкин эмас")
    for k, v in data.items():
        setattr(f, k, v)
    await db.commit()
    await db.refresh(f)
    return f


@router.put("/men/parol", status_code=status.HTTP_204_NO_CONTENT)
async def parol_ozgartir(
    body: ParolOzgartirish,
    j: Joriy = Depends(joriy_sessiya),
    db: AsyncSession = Depends(get_db),
):
    """Parol o'zgarganda boshqa barcha qurilmalardagi sessiyalar yopiladi, joriy qurilma qoladi."""
    f = j.foydalanuvchi
    togri, _ = parol_tekshir(body.eski_parol, f.parol_hash)
    if not togri:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Эски парол нотўғри")

    f.parol_hash = parol_hash(body.yangi_parol)
    await db.execute(
        update(KirishSessiyasi)
        .where(
            KirishSessiyasi.foydalanuvchi_id == f.id,
            KirishSessiyasi.id != j.sessiya.id,
            KirishSessiyasi.bekor_qilingan.is_(None),
        )
        .values(bekor_qilingan=hozir())
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/men/sessiyalar", response_model=list[SessiyaOut])
async def mening_sessiyalarim(f: Foydalanuvchi = Depends(joriy_foydalanuvchi), db: AsyncSession = Depends(get_db)):
    """Qaysi qurilmalardan kirilgan (faol sessiyalar)."""
    rows = await db.execute(
        select(KirishSessiyasi)
        .where(
            KirishSessiyasi.foydalanuvchi_id == f.id,
            KirishSessiyasi.bekor_qilingan.is_(None),
            KirishSessiyasi.tugash_vaqti > hozir(),
        )
        .order_by(KirishSessiyasi.yaratilgan.desc())
    )
    return rows.scalars().all()
