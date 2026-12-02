from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.enums import AuditAmal, db_enum


class AuditJurnali(Base):
    """Kim, qachon, nimani o'zgartirgani (eski va yangi qiymat bilan).

    Faqat qo'shiladi: API'da tahrirlash yoki o'chirish yo'q. Serverga chiqarishda MySQL API foydalanuvchisidan
    bu jadval uchun UPDATE va DELETE huquqi ham olib qo'yiladi.
    """

    __tablename__ = "audit_jurnali"
    __table_args__ = (
        Index("ix_audit_jurnali_jadval_yozuv", "jadval", "yozuv_id"),
        Index("ix_audit_jurnali_yaratilgan", "yaratilgan"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    foydalanuvchi_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("foydalanuvchilar.id", ondelete="SET NULL"), index=True
    )
    amal: Mapped[AuditAmal] = mapped_column(db_enum(AuditAmal), nullable=False)
    jadval: Mapped[str | None] = mapped_column(String(64))
    yozuv_id: Mapped[int | None] = mapped_column(BigInteger)
    eski_qiymat: Mapped[dict | None] = mapped_column(JSON)
    yangi_qiymat: Mapped[dict | None] = mapped_column(JSON)
    ip_manzil: Mapped[str | None] = mapped_column(String(45))
    yaratilgan: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
