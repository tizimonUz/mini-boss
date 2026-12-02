from sqlalchemy import Boolean, ForeignKey, Integer, SmallInteger, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import VaqtMixin
from app.models.enums import Olchov, db_enum


class Mato(VaqtMixin, Base):
    """Xomashyo: "Футер 3-ип", "Кулирка"... Qoldig'i mato_harakatlari'dan hisoblanadi."""

    __tablename__ = "matolar"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nomi: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    olchov: Mapped[Olchov] = mapped_column(db_enum(Olchov), nullable=False, server_default=text("'kg'"))
    rang_id: Mapped[int | None] = mapped_column(SmallInteger, ForeignKey("ranglar.id"))
    rasm: Mapped[str | None] = mapped_column(String(100))  # "matolar/<tasodifiy nom>", fayl diskda
    faol: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("1"))
