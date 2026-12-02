"""Audit jurnali: faqat bos ko'radi. Tahrirlash va o'chirish endpointi ataylab yo'q."""
from datetime import UTC, date, datetime, time, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import AuditJurnali, Foydalanuvchi
from app.models.enums import AuditAmal, Rol
from app.schemas.audit_jurnali import AuditOut
from app.utils.deps import rol_kerak
from app.utils.security import TOSHKENT

router = APIRouter(prefix="/audit-jurnali", tags=["Audit jurnali"])


def _utc(kun: date) -> datetime:
    """Toshkent kunining boshi (00:00), UTC'da: bazadagi vaqtlar UTC'da saqlanadi."""
    return datetime.combine(kun, time.min, tzinfo=TOSHKENT).astimezone(UTC).replace(tzinfo=None)


@router.get("", response_model=list[AuditOut])
async def jurnal(
    foydalanuvchi_id: int | None = None,
    amal: AuditAmal | None = None,
    jadval: str | None = Query(default=None, max_length=64),
    yozuv_id: int | None = None,
    dan: date | None = None,
    gacha: date | None = None,
    limit: int = Query(default=100, ge=1, le=1000),
    oldingi_id: int | None = Query(default=None, description="Sahifalash: shu id'dan kichiklarini olish"),
    _: Foydalanuvchi = Depends(rol_kerak(Rol.bos)),
    db: AsyncSession = Depends(get_db),
):
    """Yangilari birinchi. Bitta yozuv tarixi: `?jadval=ish_yozuvlari&yozuv_id=512`.
    Kim parol terib ko'rgan: `?amal=kirish_xato`. Sana (`dan`, `gacha`) Toshkent vaqti bo'yicha."""
    q = (
        select(AuditJurnali, Foydalanuvchi.fio)
        .outerjoin(Foydalanuvchi, Foydalanuvchi.id == AuditJurnali.foydalanuvchi_id)
        .order_by(AuditJurnali.id.desc())
        .limit(limit)
    )
    if foydalanuvchi_id:
        q = q.where(AuditJurnali.foydalanuvchi_id == foydalanuvchi_id)
    if amal:
        q = q.where(AuditJurnali.amal == amal)
    if jadval:
        q = q.where(AuditJurnali.jadval == jadval)
    if yozuv_id:
        q = q.where(AuditJurnali.yozuv_id == yozuv_id)
    if dan:
        q = q.where(AuditJurnali.yaratilgan >= _utc(dan))
    if gacha:
        q = q.where(AuditJurnali.yaratilgan < _utc(gacha + timedelta(days=1)))
    if oldingi_id:
        q = q.where(AuditJurnali.id < oldingi_id)
    return [
        AuditOut(
            id=a.id, foydalanuvchi_id=a.foydalanuvchi_id, fio=fio, amal=a.amal, jadval=a.jadval, yozuv_id=a.yozuv_id,
            eski_qiymat=a.eski_qiymat, yangi_qiymat=a.yangi_qiymat, ip_manzil=a.ip_manzil, yaratilgan=a.yaratilgan,
        )
        for a, fio in await db.execute(q)
    ]
