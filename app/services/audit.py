"""Audit jurnali: avtomatik yuritiladi.

Har bir flush (bazaga saqlash) paytida SQLAlchemy hodisasi qaysi yozuvlar qo'shilgani, o'zgargani, o'chirilganini
ko'radi va audit_jurnali'ga o'sha tranzaksiyaning o'zida yozadi. Shuning uchun:
- yangi endpoint qo'shilsa ham, jurnalga yozish esdan chiqmaydi;
- amal bekor bo'lsa (rollback), jurnal yozuvi ham bekor bo'ladi.

Faqat kirgan foydalanuvchi so'rovlarida ishlaydi (kontekstni `joriy_sessiya` dependency o'rnatadi).
Login, chiqish, Excel eksport kabi amallar `audit_yoz()` bilan qo'lda yoziladi.
"""
import enum
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import event, insert, inspect
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models import AuditJurnali
from app.models.enums import AuditAmal, HisobTuri

_KALIT = "audit"

# Jurnalga umuman yozilmaydigan jadvallar
_YOZILMAYDI = {"audit_jurnali", "kirish_sessiyalari"}
# Hech qachon ochiq yozilmaydigan maydonlar
_YASHIRIN = {"parol_hash", "token_hash"}
# Har bir o'zgarishda o'zi yangilanadigan maydonlar (shovqin)
_TEXNIK = {"yaratilgan", "yangilangan"}
# Login paytida o'zi yangilanadigan maydonlar: faqat shular o'zgarsa, yozilmaydi
_LOGIN_MAYDONLARI = {"oxirgi_kirish", "xato_urinishlar", "bloklangan_gacha"}


def audit_kontekst(db: AsyncSession, foydalanuvchi_id: int, ip: str | None) -> None:
    db.sync_session.info[_KALIT] = {"foydalanuvchi_id": foydalanuvchi_id, "ip": ip}


def _json(v):
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, enum.Enum):
        return v.value
    return v


def _ustunlar(obj) -> list[str]:
    return [a.key for a in inspect(obj).mapper.column_attrs]


def _qiymatlar(obj) -> dict:
    """Faqat xotirada bor qiymatlar (bazaga qo'shimcha so'rov yuborilmaydi)."""
    d = inspect(obj).dict
    return {
        k: ("***" if k in _YASHIRIN else _json(d[k]))
        for k in _ustunlar(obj)
        if k in d and k not in _TEXNIK
    }


def _yozuv_id(obj) -> int | None:
    """Birlamchi kalit (id). Yangi yozuvda flush'dan keyin `identity` hali yo'q, shuning uchun qiymatning o'zidan olinadi.
    Tarkibli kalitli jadvallarda (boshqaruvchi_bolimlari) None: kalit qiymatlari eski/yangi qiymatda bor."""
    holat = inspect(obj)
    pk = holat.mapper.primary_key
    if len(pk) != 1:
        return None
    v = holat.dict.get(holat.mapper.get_property_by_column(pk[0]).key)
    return v if isinstance(v, int) else None


def _farq(obj) -> tuple[dict, dict]:
    eski, yangi = {}, {}
    holat = inspect(obj)
    for k in _ustunlar(obj):
        if k in _TEXNIK:
            continue
        h = holat.attrs[k].history
        if not h.has_changes():
            continue
        e = h.deleted[0] if h.deleted else None
        y = h.added[0] if h.added else None
        if e == y:
            continue
        eski[k] = "***" if k in _YASHIRIN else _json(e)
        yangi[k] = "***" if k in _YASHIRIN else _json(y)
    return eski, yangi


def _shovqinmi(jadval: str, obj, ozgargan: set[str] | None) -> bool:
    if jadval == "foydalanuvchilar" and ozgargan is not None and ozgargan <= _LOGIN_MAYDONLARI:
        return True
    if jadval == "oylik_hisoblari" and getattr(obj, "hisob_turi", None) == HisobTuri.ishbay:
        # Ishbay oylik ish yozuvlaridan avtomatik qayta hisoblanadi: bu jurnalga yozilmaydi
        # (sabab bo'lgan ish yozuvi o'zgarishi allaqachon yozilgan). Bonus/jarima esa yoziladi.
        if ozgargan is None or ozgargan <= {"jami_soni", "hisoblangan"}:
            return True
    return False


@event.listens_for(Session, "after_flush")
def _flushdan_keyin(session: Session, flush_context) -> None:
    kontekst = session.info.get(_KALIT)
    if not kontekst:
        return
    qatorlar = []

    def qator(amal, obj, eski=None, yangi=None):
        qatorlar.append({
            "foydalanuvchi_id": kontekst["foydalanuvchi_id"], "amal": amal.value, "jadval": obj.__tablename__,
            "yozuv_id": _yozuv_id(obj), "eski_qiymat": eski or None, "yangi_qiymat": yangi or None,
            "ip_manzil": kontekst["ip"],
        })

    for obj in session.new:
        jadval = getattr(obj, "__tablename__", None)
        if jadval in _YOZILMAYDI or jadval is None or _shovqinmi(jadval, obj, None):
            continue
        qator(AuditAmal.tolov if jadval == "oylik_tolovlari" else AuditAmal.qoshish, obj, yangi=_qiymatlar(obj))

    for obj in session.dirty:
        jadval = getattr(obj, "__tablename__", None)
        if jadval in _YOZILMAYDI or jadval is None or not session.is_modified(obj, include_collections=False):
            continue
        eski, yangi = _farq(obj)
        if not yangi or _shovqinmi(jadval, obj, set(yangi)):
            continue
        # Yumshoq o'chirish (ochirilgan to'ldirildi) → "ochirish" amali
        amal = AuditAmal.ochirish if yangi.get("ochirilgan") and not eski.get("ochirilgan") else AuditAmal.ozgartirish
        qator(amal, obj, eski, yangi)

    for obj in session.deleted:
        jadval = getattr(obj, "__tablename__", None)
        if jadval in _YOZILMAYDI or jadval is None:
            continue
        qator(AuditAmal.ochirish, obj, eski=_qiymatlar(obj))

    if qatorlar:
        session.connection().execute(insert(AuditJurnali.__table__), qatorlar)


def audit_yoz(
    db: AsyncSession,
    amal: AuditAmal,
    foydalanuvchi_id: int | None,
    *,
    jadval: str | None = None,
    yozuv_id: int | None = None,
    yangi: dict | None = None,
    ip: str | None = None,
) -> None:
    """Qo'lda yoziladigan amallar uchun (kirish, chiqish, eksport). Commit chaqiruvchida."""
    db.add(AuditJurnali(
        foydalanuvchi_id=foydalanuvchi_id, amal=amal, jadval=jadval, yozuv_id=yozuv_id,
        yangi_qiymat={k: _json(v) for k, v in (yangi or {}).items()} or None, ip_manzil=ip,
    ))
