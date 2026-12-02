from datetime import date
from decimal import Decimal

from sqlalchemy import BigInteger, CheckConstraint, Computed, Date, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import SinxronMixin
from app.models.enums import HarakatTuri, db_enum


class MatoHarakati(SinxronMixin, Base):
    """Mato omboridagi har bir harakat. Qoldiq = kirim − bichuvga − brak ± tuzatish.

    `miqdor` har doim musbat, faqat `tuzatish`da manfiy ham bo'lishi mumkin (kamomad).
    `narx` (1 kg/metr narxi) faqat kirimda. `jami_summa`ni baza o'zi hisoblaydi.
    """

    __tablename__ = "mato_harakatlari"
    __table_args__ = (
        CheckConstraint(
            "(harakat_turi = 'tuzatish' AND miqdor <> 0) OR miqdor > 0", name="miqdor_togri"
        ),
        CheckConstraint("narx IS NULL OR narx >= 0", name="narx_manfiy_emas"),
        Index("ix_mato_harakatlari_mato_turi", "mato_id", "harakat_turi"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    mato_id: Mapped[int] = mapped_column(Integer, ForeignKey("matolar.id"), nullable=False)
    harakat_turi: Mapped[HarakatTuri] = mapped_column(db_enum(HarakatTuri), nullable=False)
    miqdor: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    narx: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    jami_summa: Mapped[Decimal | None] = mapped_column(Numeric(16, 2), Computed("miqdor * narx", persisted=True))
    yetkazuvchi_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("yetkazib_beruvchilar.id"))
    buyurtma_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("buyurtmalar.id"), index=True)
    sana: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    yaratgan_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("foydalanuvchilar.id"), nullable=False, index=True
    )
    izoh: Mapped[str | None] = mapped_column(String(255))
