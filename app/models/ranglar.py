from sqlalchemy import CHAR, Boolean, SmallInteger, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import VaqtMixin


class Rang(VaqtMixin, Base):
    __tablename__ = "ranglar"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=True)
    nomi: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    hex_kod: Mapped[str | None] = mapped_column(CHAR(7))  # "#1E3A8A": Flutter rangli doiracha chizadi
    faol: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("1"))
