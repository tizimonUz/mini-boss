from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Integer, Numeric, SmallInteger, String, text
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import VaqtMixin
from app.models.enums import Rol, db_enum


class Foydalanuvchi(VaqtMixin, Base):
    """Hamma xodimlar. Login = telefon raqami. Tikuvchi ilovaga kirmaydi: telefoni ixtiyoriy, paroli yo'q."""

    __tablename__ = "foydalanuvchilar"
    __table_args__ = (
        CheckConstraint(r"telefon REGEXP '^\\+998[0-9]{9}$'", name="telefon_format"),
        # Ilovaga kiradigan har bir rolda login (telefon) va parol bo'lishi shart
        CheckConstraint("rol = 'tikuvchi' OR (telefon IS NOT NULL AND parol_hash IS NOT NULL)", name="login_majburiy"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Ro'yxatlarda ko'rinadigan ism (majburiy). Ism/familiya alohida va ixtiyoriy
    fio: Mapped[str] = mapped_column(String(100), nullable=False)
    ism: Mapped[str | None] = mapped_column(String(50))
    familiya: Mapped[str | None] = mapped_column(String(50))
    # Qo'shimcha shaxsiy ma'lumotlar (hammasi ixtiyoriy)
    tugilgan_sana: Mapped[date | None] = mapped_column(Date)
    manzil: Mapped[str | None] = mapped_column(String(255))
    qoshimcha_telefon: Mapped[str | None] = mapped_column(String(16))  # uy/qarindosh raqami, login EMAS
    telefon: Mapped[str | None] = mapped_column(String(13), unique=True)
    parol_hash: Mapped[str | None] = mapped_column(String(255))  # tikuvchida yo'q
    rol: Mapped[Rol] = mapped_column(db_enum(Rol), nullable=False)
    # Tikuvchi qaysi bo'limda ishlaydi (boshqalarda bo'sh bo'lishi mumkin)
    bolim_id: Mapped[int | None] = mapped_column(
        SmallInteger, ForeignKey("bolimlar.id", ondelete="SET NULL"), index=True
    )
    rasm: Mapped[str | None] = mapped_column(String(100))  # profil rasmi: "xodimlar/<tasodifiy nom>"
    # Sotuvchi: bitta oylik davri uchun belgilangan summa. Davr hisoblanganda avtomatik qo'yiladi
    belgilangan_oylik: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    faol: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("1"))

    # Parolni taxmin qilishdan himoya: 5 marta xato → 15 daqiqaga bloklanadi
    xato_urinishlar: Mapped[int] = mapped_column(
        TINYINT(unsigned=True), nullable=False, server_default=text("0")
    )
    bloklangan_gacha: Mapped[datetime | None] = mapped_column(DateTime)
    oxirgi_kirish: Mapped[datetime | None] = mapped_column(DateTime)

    # Kim qo'shgan (birinchi bosda bo'sh)
    yaratgan_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("foydalanuvchilar.id", ondelete="SET NULL")
    )
