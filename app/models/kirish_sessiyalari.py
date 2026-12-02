from datetime import datetime

from sqlalchemy import BigInteger, CHAR, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.base import YaratilganMixin


class KirishSessiyasi(YaratilganMixin, Base):
    """Har bir kirish (qurilma) uchun refresh token. Tokenning o'zi emas, faqat SHA-256 hash'i saqlanadi,
    baza o'g'irlansa ham tokenlardan foydalanib bo'lmaydi."""

    __tablename__ = "kirish_sessiyalari"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    foydalanuvchi_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("foydalanuvchilar.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False, unique=True)
    qurilma: Mapped[str | None] = mapped_column(String(100))    # "Samsung A52", "Windows PC"
    ip_manzil: Mapped[str | None] = mapped_column(String(45))   # IPv6 uchun ham yetadi
    tugash_vaqti: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    bekor_qilingan: Mapped[datetime | None] = mapped_column(DateTime)  # chiqish yoki bos chiqarib yuborgan
