from sqlalchemy import Boolean, SmallInteger, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import VaqtMixin


class Razmer(VaqtMixin, Base):
    __tablename__ = "razmerlar"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=True)
    nomi: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)  # "S", "M", "XL", "42"
    tartib: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("0"))
    faol: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("1"))
