from datetime import date
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import SinxronMixin


class IshYozuvi(SinxronMixin, Base):
    """Kim, qaysi bo'limda, qaysi mahsulotdan nechta tikdi ("Иш ёзиш" ekrani).

    Yakuniy bosqich bo'limidagi (`bolimlar.yakuniy_bosqich = 1`) yozuvlar tayyor mahsulot omboriga kirim
    hisoblanadi: sotuvdagi qoldiq shulardan hisoblanadi.
    Hozircha faqat jadval tayyor. Ish yozish endpointlari keyingi bosqichda qo'shiladi.
    """

    __tablename__ = "ish_yozuvlari"
    __table_args__ = (
        CheckConstraint("soni > 0", name="soni_musbat"),
        Index("ix_ish_yozuvlari_mahsulot", "model_id", "tur_id", "rang_id", "razmer_id"),
        Index("ix_ish_yozuvlari_sana_bolim", "sana", "bolim_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sana: Mapped[date] = mapped_column(Date, nullable=False)
    ishchi_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("foydalanuvchilar.id"), nullable=False, index=True
    )
    bolim_id: Mapped[int] = mapped_column(SmallInteger, ForeignKey("bolimlar.id"), nullable=False)
    buyurtma_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("buyurtmalar.id"), index=True)

    model_id: Mapped[int] = mapped_column(Integer, ForeignKey("modellar.id"), nullable=False)
    tur_id: Mapped[int] = mapped_column(SmallInteger, ForeignKey("mahsulot_turlari.id"), nullable=False)
    rang_id: Mapped[int | None] = mapped_column(SmallInteger, ForeignKey("ranglar.id"))
    razmer_id: Mapped[int | None] = mapped_column(SmallInteger, ForeignKey("razmerlar.id"))
    soni: Mapped[int] = mapped_column(Integer, nullable=False)

    # Ishbay narx: server ishbay_narxlar jadvalidan o'zi qo'yadi, klient yubormaydi
    narx: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, server_default=text("0.00"))
    summa: Mapped[Decimal] = mapped_column(Numeric(14, 2), Computed("soni * narx", persisted=True))

    yozgan_id: Mapped[int] = mapped_column(Integer, ForeignKey("foydalanuvchilar.id"), nullable=False)
    izoh: Mapped[str | None] = mapped_column(String(255))
