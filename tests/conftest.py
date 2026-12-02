"""Test muhiti.

Testlar HECH QACHON haqiqiy `mini_boss` bazasida ishlamaydi: alohida `mini_boss_test` bazasi ishlatiladi
(yo'q bo'lsa yaratiladi va Alembic bilan eng oxirgi sxemaga keltiriladi). Rasmlar vaqtinchalik papkaga yoziladi.

Muhim: bu sozlamalar `app` import qilinishidan OLDIN o'rnatilishi kerak, shuning uchun fayl boshida turibdi.
"""
import os
import tempfile
from pathlib import Path

os.environ["DB_NAME"] = os.environ.get("TEST_DB_NAME", "mini_boss_test")
os.environ["MEDIA_DIR"] = tempfile.mkdtemp(prefix="mini_boss_test_media_")

import pymysql  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

from app.database.config import settings  # noqa: E402
from tests import yordamchi  # noqa: E402

ILDIZ = Path(__file__).resolve().parents[1]

if settings.DB_NAME == "mini_boss":
    raise RuntimeError("Testlar haqiqiy 'mini_boss' bazasida ishga tushirilmaydi!")


@pytest.fixture(scope="session", autouse=True)
def test_bazasi():
    """Test bazasini yaratish va migratsiyalarni qo'llash (bir marta, hamma testlardan oldin)."""
    # Baza yaratish va migratsiya — huquqi kengroq migratsiya foydalanuvchisi bilan (ilova foydalanuvchisi buni qila olmaydi)
    user, parol = settings.MIGRATSIYA_USER
    ulanish = pymysql.connect(host=settings.DB_HOST, port=settings.DB_PORT, user=user, password=parol, charset="utf8mb4")
    with ulanish.cursor() as c:
        c.execute(f"CREATE DATABASE IF NOT EXISTS `{settings.DB_NAME}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
    ulanish.close()
    command.upgrade(Config(str(ILDIZ / "alembic.ini")), "head")
    yield


@pytest.fixture(autouse=True)
def tekshiruvlar():
    yordamchi.boshla()
    yield
