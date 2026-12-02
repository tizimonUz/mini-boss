from sqlalchemy import Boolean, SmallInteger, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import VaqtMixin


class MahsulotTuri(VaqtMixin, Base):
    """Mahsulot turi: "Эркаклар", "Аёллар", "Болалар"..."""

    __tablename__ = "mahsulot_turlari"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=True)
    nomi: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    faol: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("1"))
