from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, SmallInteger, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import VaqtMixin


class IshbayNarx(VaqtMixin, Base):
    """Bitta dona uchun ishbay haq: qaysi model + tur, qaysi bo'limda, qaysi sanadan boshlab.

    Narx o'zgarsa, eski yozuv o'chirilmaydi: unga `amal_oxiri` qo'yiladi va yangi yozuv ochiladi.
    Shunda o'tgan oylardagi ish yozuvlari eski narx bilan qoladi.
    """

    __tablename__ = "ishbay_narxlar"
    __table_args__ = (
        CheckConstraint("narx >= 0", name="narx_manfiy_emas"),
        CheckConstraint("amal_oxiri IS NULL OR amal_oxiri >= amal_boshi", name="sanalar_tartibi"),
        UniqueConstraint("model_id", "tur_id", "bolim_id", "amal_boshi", name="uq_ishbay_narxlar_kalit_sana"),
        Index("ix_ishbay_narxlar_qidiruv", "model_id", "tur_id", "bolim_id", "amal_boshi"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[int] = mapped_column(Integer, ForeignKey("modellar.id"), nullable=False)
    tur_id: Mapped[int] = mapped_column(SmallInteger, ForeignKey("mahsulot_turlari.id"), nullable=False)
    bolim_id: Mapped[int] = mapped_column(SmallInteger, ForeignKey("bolimlar.id"), nullable=False)
    narx: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    amal_boshi: Mapped[date] = mapped_column(Date, nullable=False)
    amal_oxiri: Mapped[date | None] = mapped_column(Date)  # bo'sh = hozir ham amalda
    yaratgan_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("foydalanuvchilar.id", ondelete="SET NULL"))
