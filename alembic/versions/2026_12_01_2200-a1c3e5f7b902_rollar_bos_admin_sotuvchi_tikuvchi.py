"""rollar: bos, admin, sotuvchi, tikuvchi

Eski rollar yangisiga o'tkaziladi: boshliq → bos, boshqaruvchi → admin, ishchi → tikuvchi.
Yangi rol: sotuvchi.

Revision ID: a1c3e5f7b902
Revises: 4b9d5a2c7fdc
Create Date: 2026-12-01 22:00:00

"""
from typing import Sequence, Union

from alembic import op

revision: str = "a1c3e5f7b902"
down_revision: Union[str, Sequence[str], None] = "4b9d5a2c7fdc"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ESKI = "'boshliq','boshqaruvchi','ishchi'"
_YANGI = "'bos','admin','sotuvchi','tikuvchi'"
_MOS = [("boshliq", "bos"), ("boshqaruvchi", "admin"), ("ishchi", "tikuvchi")]


def _ozgartir(dan: str, ga: str, juftlar: list[tuple[str, str]]) -> None:
    # 1) vaqtincha ikkala ro'yxat ham ruxsat, 2) qiymatlarni ko'chirish, 3) faqat yangisi qoladi
    op.execute(f"ALTER TABLE foydalanuvchilar MODIFY rol ENUM({dan},{ga}) NOT NULL")
    for eski, yangi in juftlar:
        op.execute(f"UPDATE foydalanuvchilar SET rol = '{yangi}' WHERE rol = '{eski}'")
    op.execute(f"ALTER TABLE foydalanuvchilar MODIFY rol ENUM({ga}) NOT NULL")


def upgrade() -> None:
    _ozgartir(_ESKI, _YANGI, _MOS)


def downgrade() -> None:
    # sotuvchi eski tizimda yo'q: ishchi qilib qaytariladi
    _ozgartir(_YANGI, _ESKI, [(y, e) for e, y in _MOS] + [("sotuvchi", "ishchi")])
