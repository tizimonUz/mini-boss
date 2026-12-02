from sqlalchemy import ForeignKey, Integer, SmallInteger
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class BoshqaruvchiBolim(Base):
    """Qaysi admin qaysi bo'limlarni boshqaradi (ko'pga-ko'p bog'lanish)."""

    __tablename__ = "boshqaruvchi_bolimlari"

    boshqaruvchi_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("foydalanuvchilar.id", ondelete="CASCADE"), primary_key=True
    )
    bolim_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("bolimlar.id", ondelete="CASCADE"), primary_key=True, index=True
    )
