from datetime import date

from sqlalchemy import CheckConstraint, Date, ForeignKey, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import VaqtMixin
from app.models.enums import BuyurtmaHolat, db_enum


class Buyurtma(VaqtMixin, Base):
    """Заказ: "Футболка Classic — 1000 дона, 15-декабргача". Bajarilishi ish yozuvlaridan hisoblanadi (340/1000, 34%)."""

    __tablename__ = "buyurtmalar"
    __table_args__ = (CheckConstraint("reja_soni > 0", name="reja_musbat"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[int] = mapped_column(Integer, ForeignKey("modellar.id"), nullable=False, index=True)
    mijoz_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("mijozlar.id"), index=True)
    reja_soni: Mapped[int] = mapped_column(Integer, nullable=False)
    muddat: Mapped[date | None] = mapped_column(Date)
    holat: Mapped[BuyurtmaHolat] = mapped_column(
        db_enum(BuyurtmaHolat), nullable=False, server_default=text("'yangi'"), index=True
    )
    izoh: Mapped[str | None] = mapped_column(String(255))
    yaratgan_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("foydalanuvchilar.id", ondelete="SET NULL"))
