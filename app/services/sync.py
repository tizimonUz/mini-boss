"""Offline sinxronizatsiya: "oxirgi marta olganimdan beri nima o'zgardi?" (GET /sync/pull).

Qoidalar:
- Har bir rol faqat REST endpointlarda ko'ra oladigan ma'lumotni oladi (bir xil filtrlar, bir xil sxemalar):
  tikuvchiga sotuv yo'q, sotuvchiga narx yo'q, admin faqat o'z bo'limlari va o'z yozuvlari...
- Kursor ilova uchun shunchaki matn: javobdagi `keyingi_kursor`ni saqlab, keyingi so'rovda qaytaradi.
  Ichida bazaning vaqti (UTC) bor, 60 soniya orqaga surilgan: shu oraliqda commit bo'lgan yozuvlar tushib qolmasligi
  uchun. Shuning uchun bir yozuv ikki marta kelishi mumkin: ilova id bo'yicha "yangila yoki qo'sh" (upsert) qiladi.
- Yumshoq o'chirilganlar (`ochirilgan` to'ldirilgan) o'zi bilan keladi; butunlay o'chirilganlar (model, mijoz...)
  audit jurnalidan olinib, `ochirilganlar` ro'yxatida beriladi.
- Birinchi sinxronda (since yo'q) sotuv, ish va mato harakatlari faqat oxirgi SYNC_BOSHLANGICH_KUN kunlik beriladi.
"""
import base64
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Callable

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.config import settings
from app.models import (
    AuditJurnali,
    Bolim,
    Buyurtma,
    BuyurtmaTarkibi,
    Foydalanuvchi,
    IshYozuvi,
    MahsulotTuri,
    Mato,
    MatoHarakati,
    Mijoz,
    Model,
    Rang,
    Razmer,
    Sotuv,
    YetkazibBeruvchi,
)
from app.models.enums import KIRADIGAN_ROLLAR, NAZORATCHILAR, AuditAmal, Rol
from app.schemas.bolimlar import BolimOut
from app.schemas.buyurtmalar import BuyurtmaOut
from app.schemas.foydalanuvchilar import FoydalanuvchiOut
from app.schemas.ish_yozuvlari import IshYozuviBosOut, IshYozuviOut
from app.schemas.mahsulot_turlari import MahsulotTuriOut
from app.schemas.mato_harakatlari import HarakatOut
from app.schemas.matolar import MatoOut
from app.schemas.mijozlar import MijozOut
from app.schemas.modellar import ModelOut
from app.schemas.ranglar import RangOut
from app.schemas.razmerlar import RazmerOut
from app.schemas.sotuvlar import SotuvBosOut, SotuvOut
from app.schemas.yetkazib_beruvchilar import YetkazibBeruvchiOut
from app.services.buyurtma import royxat_chiqar
from app.utils.deps import ruxsatli_bolimlar
from app.utils.security import bugun

HAMMA = KIRADIGAN_ROLLAR  # tikuvchi ilovaga kirmaydi
_ISHLAB = frozenset({Rol.bos, Rol.admin, Rol.boshqaruvchi})
_SOTUV = frozenset({Rol.bos, Rol.admin, Rol.boshqaruvchi, Rol.sotuvchi})

# Qaysi jadval o'zgarishi qaysi rollarga tegishli. Real-time signal ham shu ro'yxat bo'yicha yuboriladi.
JADVAL_ROLLARI: dict[str, frozenset[Rol]] = {
    "modellar": HAMMA,
    "mahsulot_turlari": HAMMA,
    "ranglar": HAMMA,
    "razmerlar": HAMMA,
    "foydalanuvchilar": HAMMA,   # har kim kamida o'zini oladi
    "bolimlar": _ISHLAB,
    "mijozlar": _SOTUV,
    "buyurtmalar": _SOTUV,
    "sotuvlar": _SOTUV,
    "ish_yozuvlari": _ISHLAB,
    "matolar": _ISHLAB,
    "yetkazib_beruvchilar": _ISHLAB,
    "mato_harakatlari": _ISHLAB,
}
# Boshqa jadval o'zgarishi qaysi sinxron jadvalga tegishli (real-time signal uchun)
JADVAL_TAXALLUSI = {"buyurtma_tarkibi": "buyurtmalar"}
# Butunlay o'chiriladigan (yumshoq emas) jadvallar: o'chirilganlari audit jurnalidan olinadi
_QATTIQ_OCHIRILADI = {"modellar", "mahsulot_turlari", "ranglar", "razmerlar", "bolimlar", "mijozlar",
                      "matolar", "yetkazib_beruvchilar", "buyurtmalar"}
_ORQAGA = timedelta(seconds=60)


@dataclass
class _Jadval:
    model: Any
    shartlar: list
    chiqar: Callable[[Any], dict]
    oyna_ustuni: Any = None   # birinchi sinxronda shu sana ustuni bo'yicha cheklanadi


def _dict(sxema, obj) -> dict:
    d = sxema.model_validate(obj).model_dump(mode="json")
    if hasattr(obj, "ochirilgan"):
        d["ochirilgan"] = obj.ochirilgan.isoformat() + "Z" if obj.ochirilgan else None  # UTC, boshqa vaqtlar kabi
    return d


def _tikuvchi_qisqa(x: Foydalanuvchi) -> dict:
    """Admin/boshqaruvchi boshqa xodimni shunchalik ko'radi (telefonsiz). `faol`: bloklansa ro'yxatdan olib tashlash uchun."""
    return {"id": x.id, "fio": x.fio, "bolim_id": x.bolim_id, "rol": x.rol.value, "faol": x.faol,
            "rasm_url": f"/rasmlar/{x.rasm}.webp" if x.rasm else None,
            "rasm_kichik_url": f"/rasmlar/{x.rasm}_kichik.webp" if x.rasm else None}


async def _jadvallar(db: AsyncSession, f: Foydalanuvchi) -> dict[str, _Jadval]:
    rol = f.rol
    ruxsat = await ruxsatli_bolimlar(db, f)  # bos, admin: None
    j: dict[str, _Jadval] = {
        "modellar": _Jadval(Model, [], lambda o: _dict(ModelOut, o)),
        "mahsulot_turlari": _Jadval(MahsulotTuri, [], lambda o: _dict(MahsulotTuriOut, o)),
        "ranglar": _Jadval(Rang, [], lambda o: _dict(RangOut, o)),
        "razmerlar": _Jadval(Razmer, [], lambda o: _dict(RazmerOut, o)),
    }

    # Foydalanuvchilar
    if rol == Rol.bos:
        j["foydalanuvchilar"] = _Jadval(Foydalanuvchi, [], lambda o: _dict(FoydalanuvchiOut, o))
    elif rol == Rol.admin:
        # asosiy boshqaruvchi: hamma tikuvchilar va boshqaruvchilar (qisqa)
        j["foydalanuvchilar"] = _Jadval(
            Foydalanuvchi,
            [(Foydalanuvchi.id == f.id) | Foydalanuvchi.rol.in_([Rol.tikuvchi, Rol.boshqaruvchi])],
            lambda o: _dict(FoydalanuvchiOut, o) if o.id == f.id else _tikuvchi_qisqa(o),
        )
    elif rol == Rol.boshqaruvchi:
        j["foydalanuvchilar"] = _Jadval(
            Foydalanuvchi,
            [(Foydalanuvchi.id == f.id) | ((Foydalanuvchi.rol == Rol.tikuvchi) & Foydalanuvchi.bolim_id.in_(ruxsat or {-1}))],
            lambda o: _dict(FoydalanuvchiOut, o) if o.id == f.id else _tikuvchi_qisqa(o),
        )
    else:
        j["foydalanuvchilar"] = _Jadval(Foydalanuvchi, [Foydalanuvchi.id == f.id], lambda o: _dict(FoydalanuvchiOut, o))

    # Bo'limlar
    if rol in _ISHLAB:
        j["bolimlar"] = _Jadval(Bolim, [], lambda o: _dict(BolimOut, o))

    # Sotuv tomoni
    if rol in JADVAL_ROLLARI["sotuvlar"]:
        j["mijozlar"] = _Jadval(Mijoz, [], lambda o: _dict(MijozOut, o))
        j["buyurtmalar"] = _Jadval(Buyurtma, [], None)  # alohida: bajarilish foizi va tarkib bilan
        if rol == Rol.bos:
            j["sotuvlar"] = _Jadval(Sotuv, [], lambda o: _dict(SotuvBosOut, o), Sotuv.sana)
        else:
            j["sotuvlar"] = _Jadval(Sotuv, [Sotuv.bergan_id == f.id], lambda o: _dict(SotuvOut, o), Sotuv.sana)

    # Ish yozuvlari
    if rol in NAZORATCHILAR:
        j["ish_yozuvlari"] = _Jadval(IshYozuvi, [], lambda o: _dict(IshYozuviBosOut, o), IshYozuvi.sana)
    elif rol == Rol.boshqaruvchi:
        j["ish_yozuvlari"] = _Jadval(IshYozuvi, [IshYozuvi.bolim_id.in_(ruxsat or {-1})],
                                     lambda o: _dict(IshYozuviOut, o), IshYozuvi.sana)

    # Mato ombori
    if rol in _ISHLAB:
        j["matolar"] = _Jadval(Mato, [], lambda o: _dict(MatoOut, o))
        j["yetkazib_beruvchilar"] = _Jadval(YetkazibBeruvchi, [], lambda o: _dict(YetkazibBeruvchiOut, o))
        shart = [] if rol in NAZORATCHILAR else [MatoHarakati.yaratgan_id == f.id]
        j["mato_harakatlari"] = _Jadval(MatoHarakati, shart, lambda o: _dict(HarakatOut, o), MatoHarakati.sana)
    return j


async def _buyurtmalar_chiqar(db: AsyncSession, rows: list[Buyurtma]) -> list[dict]:
    if not rows:
        return []
    asosiy = await royxat_chiqar(db, rows)
    tarkiblar: dict[int, list[dict]] = {}
    for q in (await db.execute(
        select(BuyurtmaTarkibi).where(BuyurtmaTarkibi.buyurtma_id.in_([b.id for b in rows])).order_by(BuyurtmaTarkibi.id)
    )).scalars():
        tarkiblar.setdefault(q.buyurtma_id, []).append(
            {"tur_id": q.tur_id, "rang_id": q.rang_id, "razmer_id": q.razmer_id, "soni": q.soni}
        )
    return [{**b.model_dump(mode="json"), "tarkib": tarkiblar.get(b.id, [])} for b in asosiy]


class KursorXato(ValueError):
    pass


def kursor_och(matn: str | None) -> dict:
    """Kursor ilova uchun shunchaki matn (token). Ichida:
    t: since (UTC, ISO) yoki None (birinchi sinxron) · p: sahifalanayotgan jadvallar {jadval: [yangilangan, id]} ·
    k: sahifalash tugagach beriladigan keyingi since.
    Qulaylik uchun oddiy ISO sana ham qabul qilinadi ("2026-12-01T00:00:00")."""
    if not matn:
        return {"t": None, "p": {}, "k": None}
    try:
        d = json.loads(base64.urlsafe_b64decode(matn.encode() + b"=" * (-len(matn) % 4)))
        return {"t": d.get("t"), "p": {k: list(v) for k, v in (d.get("p") or {}).items()}, "k": d.get("k")}
    except Exception:
        pass
    try:
        vaqt = datetime.fromisoformat(matn)
    except ValueError:
        raise KursorXato("Курсор нотўғри")
    if vaqt.tzinfo is not None:
        vaqt = vaqt.astimezone(UTC).replace(tzinfo=None)
    return {"t": vaqt.isoformat(), "p": {}, "k": None}


def _kursor_yop(d: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode()).decode().rstrip("=")


async def pull(db: AsyncSession, f: Foydalanuvchi, kursor: str | None) -> dict:
    """Sahifalash (pagination) har bir jadval uchun alohida (yangilangan, id) juftligi bo'yicha: bir soniyada
    limitdan ko'p yozuv o'zgargan bo'lsa ham (masalan, ommaviy yangilanish), birorta yozuv tushib qolmaydi."""
    k = kursor_och(kursor)
    since = datetime.fromisoformat(k["t"]) if k["t"] else None
    sahifalash = k["p"]  # bo'sh emas: oldingi javob "yana_bor" edi, faqat shu jadvallar davom ettiriladi
    db_vaqti: datetime = await db.scalar(select(func.now()))
    limit = settings.SYNC_JADVAL_LIMIT
    oyna_boshi = bugun() - timedelta(days=settings.SYNC_BOSHLANGICH_KUN)
    jadvallar = await _jadvallar(db, f)
    if sahifalash:
        jadvallar = {n: j for n, j in jadvallar.items() if n in sahifalash}

    natija: dict[str, list[dict]] = {}
    davom: dict[str, list] = {}
    for nom, j in jadvallar.items():
        q = select(j.model).where(*j.shartlar)
        if since is not None:
            q = q.where(j.model.yangilangan >= since)
        elif j.oyna_ustuni is not None:
            q = q.where(j.oyna_ustuni >= oyna_boshi)
        if nom in sahifalash:
            vaqt, oxirgi_id = datetime.fromisoformat(sahifalash[nom][0]), int(sahifalash[nom][1])
            q = q.where(or_(j.model.yangilangan > vaqt, and_(j.model.yangilangan == vaqt, j.model.id > oxirgi_id)))
        rows = list((await db.execute(q.order_by(j.model.yangilangan, j.model.id).limit(limit + 1))).scalars())
        if len(rows) > limit:
            rows = rows[:limit]
            davom[nom] = [rows[-1].yangilangan.isoformat(), rows[-1].id]
        natija[nom] = await _buyurtmalar_chiqar(db, rows) if nom == "buyurtmalar" else [j.chiqar(o) for o in rows]

    # Butunlay o'chirilganlar (audit jurnalidan), har bir sinxron aylanishining birinchi sahifasida
    ochirilganlar: dict[str, list[int]] = {}
    if since is not None and not sahifalash:
        korinadi = [n for n in jadvallar if n in _QATTIQ_OCHIRILADI]
        for jadval, yid in await db.execute(
            select(AuditJurnali.jadval, AuditJurnali.yozuv_id).where(
                AuditJurnali.amal == AuditAmal.ochirish,
                AuditJurnali.jadval.in_(korinadi),
                AuditJurnali.yaratilgan >= since,
                AuditJurnali.yozuv_id.is_not(None),
            )
        ):
            ochirilganlar.setdefault(jadval, []).append(yid)

    # Keyingi aylanish shu sinxron boshlangan vaqtdan (60 soniya ortga surib) boshlanadi
    keyingi_since = k["k"] or (db_vaqti - _ORQAGA).isoformat()
    if davom:
        # Hammasi sig'madi: ilova darhol keyingi kursor bilan yana so'raydi
        keyingi = _kursor_yop({"t": k["t"], "p": davom, "k": keyingi_since})
    else:
        keyingi = _kursor_yop({"t": keyingi_since, "p": {}, "k": None})
    return {
        "server_vaqti": db_vaqti,
        "keyingi_kursor": keyingi,
        "yana_bor": bool(davom),
        "jadvallar": natija,
        "ochirilganlar": ochirilganlar,
    }
