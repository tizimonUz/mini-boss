from sqlalchemy import Boolean, SmallInteger, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import VaqtMixin


class Bolim(VaqtMixin, Base):
    """Sex bo'limlari: Бичув, Тикув, Аверлок, Дазмол, Қадоқлаш..."""

    __tablename__ = "bolimlar"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=True)
    nomi: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    tartib: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("0"))
    # Oxirgi bosqich (masalan Қадоқлаш): shu bo'limdan chiqqan mahsulot "tayyor" hisoblanadi
    yakuniy_bosqich: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("0"))
    faol: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("1"))
