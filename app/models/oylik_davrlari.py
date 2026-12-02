from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import YaratilganMixin
from app.models.enums import DavrHolat, db_enum


class OylikDavri(YaratilganMixin, Base):
    """Oylik hisoblanadigan davr: "16–30 ноябрь". Davrlar bir-birining ustiga tushmaydi."""

    __tablename__ = "oylik_davrlari"
    __table_args__ = (CheckConstraint("tugash >= boshlanish", name="sanalar_tartibi"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    boshlanish: Mapped[date] = mapped_column(Date, nullable=False, unique=True)
    tugash: Mapped[date] = mapped_column(Date, nullable=False, unique=True)
    holat: Mapped[DavrHolat] = mapped_column(
        db_enum(DavrHolat), nullable=False, server_default=text("'ochiq'")
    )
    yopgan_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("foydalanuvchilar.id", ondelete="SET NULL"))
    yopilgan: Mapped[datetime | None] = mapped_column(DateTime)
