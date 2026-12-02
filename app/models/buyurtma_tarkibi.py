from sqlalchemy import CheckConstraint, ForeignKey, Integer, SmallInteger
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class BuyurtmaTarkibi(Base):
    """Buyurtma ichida: qaysi tur, rang, razmerdan nechta ("Эркак, қора, XL — 200 та")."""

    __tablename__ = "buyurtma_tarkibi"
    __table_args__ = (CheckConstraint("soni > 0", name="soni_musbat"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    buyurtma_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("buyurtmalar.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tur_id: Mapped[int] = mapped_column(SmallInteger, ForeignKey("mahsulot_turlari.id"), nullable=False)
    rang_id: Mapped[int | None] = mapped_column(SmallInteger, ForeignKey("ranglar.id"))
    razmer_id: Mapped[int | None] = mapped_column(SmallInteger, ForeignKey("razmerlar.id"))
    soni: Mapped[int] = mapped_column(Integer, nullable=False)
