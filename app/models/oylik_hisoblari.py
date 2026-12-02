from decimal import Decimal

from sqlalchemy import CheckConstraint, Computed, ForeignKey, Integer, Numeric, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import VaqtMixin
from app.models.enums import HisobTuri, db_enum


class OylikHisobi(VaqtMixin, Base):
    """Bitta xodimning (tikuvchi yoki sotuvchi) bitta davrdagi oyligi.

    ishbay (tikuvchi): `jami_soni` va `hisoblangan` ish yozuvlaridan avtomatik (davr ochiq bo'lsa har safar yangilanadi).
    belgilangan (sotuvchi): `hisoblangan` = sotuvchining belgilangan oyligi; bos shu davr uchun qo'lda o'zgartira oladi.
    `bonus` va `jarima`ni bos qo'lda kiritadi. `jami_summa`ni baza o'zi hisoblaydi.
    """

    __tablename__ = "oylik_hisoblari"
    __table_args__ = (
        UniqueConstraint("davr_id", "ishchi_id", name="uq_oylik_hisoblari_davr_ishchi"),
        CheckConstraint("bonus >= 0 AND jarima >= 0", name="bonus_jarima_manfiy_emas"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    davr_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("oylik_davrlari.id", ondelete="CASCADE"), nullable=False
    )
    ishchi_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("foydalanuvchilar.id"), nullable=False, index=True
    )
    hisob_turi: Mapped[HisobTuri] = mapped_column(
        db_enum(HisobTuri), nullable=False, server_default=text("'ishbay'")
    )
    jami_soni: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    hisoblangan: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, server_default=text("0.00"))
    bonus: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, server_default=text("0.00"))
    jarima: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, server_default=text("0.00"))
    jami_summa: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), Computed("hisoblangan + bonus - jarima", persisted=True)
    )
    izoh: Mapped[str | None] = mapped_column(String(255))
