from datetime import datetime

from app.schemas.base import UtcVaqt
from pydantic import BaseModel

from app.models.enums import AuditAmal


class AuditOut(BaseModel):
    id: int
    foydalanuvchi_id: int | None
    fio: str | None           # kim (o'chirilgan foydalanuvchi bo'lsa bo'sh)
    amal: AuditAmal
    jadval: str | None
    yozuv_id: int | None
    eski_qiymat: dict | None  # o'zgarishdan oldin (faqat o'zgargan maydonlar)
    yangi_qiymat: dict | None # o'zgarishdan keyin
    ip_manzil: str | None
    yaratilgan: UtcVaqt      # UTC
