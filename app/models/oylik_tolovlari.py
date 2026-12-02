from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.enums import TolovTuri, TolovUsuli, db_enum


class OylikTolovi(Base):
    """Tikuvchiga berilgan pul: avans yoki oylik ("Тўланди" tugmasi)."""

    __tablename__ = "oylik_tolovlari"
    __table_args__ = (
        CheckConstraint("summa > 0", name="summa_musbat"),
        Index("ix_oylik_tolovlari_davr_ishchi", "davr_id", "ishchi_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    davr_id: Mapped[int] = mapped_column(Integer, ForeignKey("oylik_davrlari.id"), nullable=False)
    ishchi_id: Mapped[int] = mapped_column(Integer, ForeignKey("foydalanuvchilar.id"), nullable=False)
    summa: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    tolov_turi: Mapped[TolovTuri] = mapped_column(db_enum(TolovTuri), nullable=False)
    usul: Mapped[TolovUsuli] = mapped_column(db_enum(TolovUsuli), nullable=False, server_default=text("'naqd'"))
    tolangan_vaqt: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    tolagan_id: Mapped[int] = mapped_column(Integer, ForeignKey("foydalanuvchilar.id"), nullable=False)
    izoh: Mapped[str | None] = mapped_column(String(255))
