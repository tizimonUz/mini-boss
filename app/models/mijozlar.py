from sqlalchemy import Boolean, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import SinxronMixin


class Mijoz(SinxronMixin, Base):
    """Mahsulot beriladigan do'konlar va xaridorlar. Sotuvchi offline'da ham yangi mijoz qo'sha oladi."""

    __tablename__ = "mijozlar"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nomi: Mapped[str] = mapped_column(String(150), nullable=False, unique=True)
    telefon: Mapped[str | None] = mapped_column(String(13))
    manzil: Mapped[str | None] = mapped_column(String(255))
    izoh: Mapped[str | None] = mapped_column(String(255))
    faol: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("1"))
