"""Barcha modellar uchun umumiy maydonlar (mixin'lar)."""
import uuid as _uuid
from datetime import datetime

from sqlalchemy import CHAR, DateTime, FetchedValue, text
from sqlalchemy.orm import Mapped, mapped_column


class YaratilganMixin:
    """`yaratilgan`: yozuv qachon yaratilgan. Qiymatni MySQL o'zi qo'yadi."""

    yaratilgan: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )


class VaqtMixin(YaratilganMixin):
    """`yaratilgan` + `yangilangan`. `yangilangan`ni har bir UPDATE'da MySQL o'zi yangilaydi.
    Keyinchalik offline sinxronizatsiyada "nima o'zgardi" deb shu ustun bo'yicha qaraladi."""

    yangilangan: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
        server_onupdate=FetchedValue(),  # ORM biladi: qiymatni baza o'zgartiradi
    )


class SinxronMixin(VaqtMixin):
    """Offline yaratilishi mumkin bo'lgan yozuvlar uchun.

    - `uuid`: yozuvning ID'sini qurilmaning o'zi yaratadi (internet bo'lmasa ham). Bir xil uuid bilan
      so'rov qayta kelsa (internet uzilib, qayta yuborilsa), yozuv ikki marta tushmaydi.
    - `ochirilgan`: yozuv bazadan o'chirilmaydi, belgilanadi. Boshqa qurilmalar ham "o'chdi" deb biladi.
    """

    uuid: Mapped[str] = mapped_column(
        CHAR(36), nullable=False, unique=True, default=lambda: str(_uuid.uuid4())
    )
    ochirilgan: Mapped[datetime | None] = mapped_column(DateTime)
