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
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import SinxronMixin


class Sotuv(SinxronMixin, Base):
    """Tayyor mahsulotni sotuvga berish ("Сотувга бериш" ekrani).

    Narxni faqat bos kiritadi va ko'radi. Sotuvchi va admin faqat nima, qancha, kimga berilganini yozadi.
    """

    __tablename__ = "sotuvlar"
    __table_args__ = (
        CheckConstraint("soni > 0", name="soni_musbat"),
        CheckConstraint("narx IS NULL OR narx >= 0", name="narx_manfiy_emas"),
        # Qoldiq hisoblashda shu ustunlar bo'yicha guruhlanadi
        Index("ix_sotuvlar_mahsulot", "model_id", "tur_id", "rang_id", "razmer_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sana: Mapped[date] = mapped_column(Date, nullable=False, index=True)

    model_id: Mapped[int] = mapped_column(Integer, ForeignKey("modellar.id"), nullable=False)
    tur_id: Mapped[int] = mapped_column(SmallInteger, ForeignKey("mahsulot_turlari.id"), nullable=False)
    rang_id: Mapped[int | None] = mapped_column(SmallInteger, ForeignKey("ranglar.id"))
    razmer_id: Mapped[int | None] = mapped_column(SmallInteger, ForeignKey("razmerlar.id"))
    soni: Mapped[int] = mapped_column(Integer, nullable=False)

    mijoz_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("mijozlar.id"), index=True)
    buyurtma_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("buyurtmalar.id"), index=True)

    narx: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # Bazaning o'zi hisoblaydi: klientdan kelgan summa hech qachon qabul qilinmaydi
    jami_summa: Mapped[Decimal | None] = mapped_column(
        Numeric(16, 2), Computed("soni * narx", persisted=True)
    )

    bergan_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("foydalanuvchilar.id"), nullable=False, index=True
    )
    izoh: Mapped[str | None] = mapped_column(String(255))
