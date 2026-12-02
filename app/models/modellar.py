from sqlalchemy import Boolean, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import VaqtMixin


class Model(VaqtMixin, Base):
    """Kiyim modeli: "Футболка Classic", "Худи Oversize"..."""

    __tablename__ = "modellar"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nomi: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    tavsif: Mapped[str | None] = mapped_column(String(255))
    rasm: Mapped[str | None] = mapped_column(String(100))  # "modellar/<tasodifiy nom>", fayl diskda
    faol: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("1"))
