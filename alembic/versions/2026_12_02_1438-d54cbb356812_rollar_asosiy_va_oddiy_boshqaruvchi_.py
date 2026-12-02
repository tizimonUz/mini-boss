"""rollar asosiy va oddiy boshqaruvchi tikuvchi loginsiz

Revision ID: d54cbb356812
Revises: c8e0ce80823b
Create Date: 2026-12-02 14:38:09.951152

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision: str = 'd54cbb356812'
down_revision: Union[str, Sequence[str], None] = 'c8e0ce80823b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1) Yangi rol qo'shiladi
    op.alter_column('foydalanuvchilar', 'rol',
               existing_type=mysql.ENUM('bos', 'admin', 'sotuvchi', 'tikuvchi'),
               type_=sa.Enum('bos', 'admin', 'boshqaruvchi', 'sotuvchi', 'tikuvchi', name='rol'),
               existing_nullable=False)
    # 2) Eski "admin" (o'z bo'limlariga ish yozadigan) endi oddiy boshqaruvchi.
    #    Yangi "admin" (asosiy boshqaruvchi) ni bos keyin o'zi tayinlaydi.
    op.execute("UPDATE foydalanuvchilar SET rol = 'boshqaruvchi' WHERE rol = 'admin'")
    # 3) Tikuvchi ilovaga kirmaydi: sessiyalari yopiladi, paroli o'chiriladi (telefoni aloqa uchun qoladi)
    op.execute(
        "UPDATE kirish_sessiyalari SET bekor_qilingan = UTC_TIMESTAMP() "
        "WHERE bekor_qilingan IS NULL AND foydalanuvchi_id IN "
        "(SELECT id FROM (SELECT id FROM foydalanuvchilar WHERE rol = 'tikuvchi') t)"
    )
    op.alter_column('foydalanuvchilar', 'telefon', existing_type=mysql.VARCHAR(length=13), nullable=True)
    op.alter_column('foydalanuvchilar', 'parol_hash', existing_type=mysql.VARCHAR(length=255), nullable=True)
    op.execute("UPDATE foydalanuvchilar SET parol_hash = NULL WHERE rol = 'tikuvchi'")
    # 4) Ilovaga kiradigan rollarda telefon va parol majburiy
    op.create_check_constraint(
        'login_majburiy', 'foydalanuvchilar',
        "rol = 'tikuvchi' OR (telefon IS NOT NULL AND parol_hash IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint('login_majburiy', 'foydalanuvchilar', type_='check')
    # Parolsiz tikuvchilarga kirib bo'lmaydigan belgi (hash emas), telefonsizlarni qaytarib bo'lmaydi
    op.execute("UPDATE foydalanuvchilar SET parol_hash = '!' WHERE parol_hash IS NULL")
    op.alter_column('foydalanuvchilar', 'parol_hash', existing_type=mysql.VARCHAR(length=255), nullable=False)
    op.alter_column('foydalanuvchilar', 'telefon', existing_type=mysql.VARCHAR(length=13), nullable=False)
    op.execute("UPDATE foydalanuvchilar SET rol = 'admin' WHERE rol = 'boshqaruvchi'")
    op.alter_column('foydalanuvchilar', 'rol',
               existing_type=sa.Enum('bos', 'admin', 'boshqaruvchi', 'sotuvchi', 'tikuvchi', name='rol'),
               type_=mysql.ENUM('bos', 'admin', 'sotuvchi', 'tikuvchi'),
               existing_nullable=False)
