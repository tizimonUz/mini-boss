from sqlalchemy import Boolean, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import VaqtMixin


class YetkazibBeruvchi(VaqtMixin, Base):
    """Mato olib kelinadigan firma yoki odam."""

    __tablename__ = "yetkazib_beruvchilar"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nomi: Mapped[str] = mapped_column(String(150), nullable=False, unique=True)
    telefon: Mapped[str | None] = mapped_column(String(13))
    izoh: Mapped[str | None] = mapped_column(String(255))
    faol: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("1"))
