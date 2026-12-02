"""audit jurnali qulfi

Audit jurnali faqat qo'shiladi: UPDATE va DELETE baza darajasida taqiqlanadi (trigger).
Bu hamma uchun amal qiladi — ilova, root, bazaga to'g'ridan-to'g'ri kirgan odam ham jurnalni o'zgartira olmaydi.
(Foydalanuvchi o'chirilganda foydalanuvchi_id'ni NULL qiladigan FK amali triggerni ishga tushirmaydi — bu MySQL qoidasi.)

Revision ID: c36a4b2bffb8
Revises: 21062ee8af42
Create Date: 2026-12-02 08:06:49.613319

"""
from typing import Sequence, Union

from alembic import op

revision: str = 'c36a4b2bffb8'
down_revision: Union[str, Sequence[str], None] = '21062ee8af42'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_XABAR = "audit_jurnali faqat qo'shiladi: o'zgartirish va o'chirish taqiqlangan"


def upgrade() -> None:
    for amal, nom in (("UPDATE", "trg_audit_jurnali_ozgartirish_taqiq"), ("DELETE", "trg_audit_jurnali_ochirish_taqiq")):
        op.execute(
            f"CREATE TRIGGER {nom} BEFORE {amal} ON audit_jurnali FOR EACH ROW "
            f"SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = \"{_XABAR}\""
        )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_jurnali_ozgartirish_taqiq")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_jurnali_ochirish_taqiq")
