from pathlib import Path
from urllib.parse import quote_plus

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # --- Baza ---
    DB_HOST: str = "localhost"
    DB_PORT: int = 3306
    DB_USER: str = "root"
    DB_PASSWORD: str = ""
    DB_NAME: str = "mini_boss"

    # --- Xavfsizlik ---
    # Standart qiymat yo'q: .env da bo'lmasa server ishga tushmaydi (bu ataylab)
    SECRET_KEY: str = Field(min_length=32)
    JWT_ALGORITM: str = "HS256"
    ACCESS_MUDDAT_DAQIQA: int = 30
    REFRESH_MUDDAT_KUN: int = 30

    # Login himoyasi
    MAX_XATO_URINISH: int = 5
    BLOK_DAQIQA: int = 15
    KIRISH_LIMIT_DAQIQASIGA: int = 10   # bitta IP'dan /auth/kirish ga

    # true bo'lsa /docs (Swagger) ochiq. Serverda false bo'lishi shart
    DEBUG: bool = False

    # --- Himoya ---
    MAX_SOROV_MB: int = 8                  # bitta so'rov hajmi chegarasi (rasm 5 MB + zaxira)
    CORS_MANBALAR: list[str] = []          # faqat Flutter WEB uchun: ["https://app.misol.uz"]. Telefon/exe'ga kerak emas
    SESSIYA_SAQLASH_KUN: int = 30          # eskirgan login sessiyalari shuncha kundan keyin o'chiriladi

    # Migratsiya (Alembic) uchun alohida foydalanuvchi: jadval yaratish/o'zgartirish huquqi bilan.
    # Ilovaning o'zi (DB_USER) esa faqat o'qish/yozish huquqiga ega bo'ladi. Bo'sh bo'lsa DB_USER ishlatiladi.
    MIGRATSIYA_DB_USER: str = ""
    MIGRATSIYA_DB_PASSWORD: str = ""

    # --- Offline sinxronizatsiya ---
    SYNC_ORQAGA_KUN: int = 3        # offline yozilgan amal necha kun orqaga sana bilan qabul qilinadi
    SYNC_BOSHLANGICH_KUN: int = 60  # birinchi sinxronda sotuv/ish/mato tarixi necha kunlik beriladi
    SYNC_JADVAL_LIMIT: int = 2000   # bitta pull'da bitta jadvaldan eng ko'p nechta yozuv
    SYNC_PUSH_LIMIT: int = 200      # bitta push'da eng ko'p nechta amal

    # --- Rasmlar ---
    MEDIA_DIR: str = str(Path(__file__).resolve().parents[2] / "media")  # loyiha papkasidagi media/
    RASM_MAX_MB: int = 5          # yuklanadigan fayl hajmi chegarasi
    RASM_MAX_TOMON: int = 1600    # katta rasm: eng uzun tomoni (px)
    RASM_KICHIK_TOMON: int = 400  # ro'yxatlar uchun kichik nusxa (px)

    # --- Zaxira (backup): python -m app.zaxira ---
    ZAXIRA_DIR: str = str(Path(__file__).resolve().parents[2] / "zaxira")  # loyiha papkasidagi zaxira/
    ZAXIRA_SAQLASH_KUN: int = 14   # shundan eski zaxiralar o'chiriladi
    ZAXIRA_KAMIDA: int = 3         # ...lekin eng yangi shuncha zaxira har doim qoladi
    ZAXIRA_NUSXA_DIR: str = ""     # ikkinchi joy (fleshka, Google Drive papkasi): disk buzilsa ham zaxira qoladi
    # Faqat o'qiy oladigan foydalanuvchi (app.zaxira_foydalanuvchi_yarat yaratadi). Bo'sh bo'lsa migratsiya foydalanuvchisi
    ZAXIRA_DB_USER: str = ""
    ZAXIRA_DB_PASSWORD: str = ""
    MYSQL_BIN_DIR: str = ""        # mysqldump/mysql qayerda. Bo'sh: PATH va standart joylardan qidiriladi

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8-sig", extra="ignore")

    def _url(self, driver: str, user: str, parol: str) -> str:
        return (
            f"mysql+{driver}://{user}:{quote_plus(parol)}"
            f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}?charset=utf8mb4"
        )

    @property
    def DATABASE_URL(self) -> str:
        """Ilova uchun (async), cheklangan foydalanuvchi."""
        return self._url("aiomysql", self.DB_USER, self.DB_PASSWORD)

    @property
    def DATABASE_URL_SYNC(self) -> str:
        """Ilova foydalanuvchisi bilan sync ulanish (skriptlar uchun)."""
        return self._url("pymysql", self.DB_USER, self.DB_PASSWORD)

    @property
    def MIGRATSIYA_USER(self) -> tuple[str, str]:
        if self.MIGRATSIYA_DB_USER:
            return self.MIGRATSIYA_DB_USER, self.MIGRATSIYA_DB_PASSWORD
        return self.DB_USER, self.DB_PASSWORD

    @property
    def ZAXIRA_USER(self) -> tuple[str, str]:
        if self.ZAXIRA_DB_USER:
            return self.ZAXIRA_DB_USER, self.ZAXIRA_DB_PASSWORD
        return self.MIGRATSIYA_USER

    @property
    def MIGRATSIYA_URL(self) -> str:
        """Alembic migratsiyalari uchun (sync), jadval yaratish huquqi bor foydalanuvchi."""
        return self._url("pymysql", *self.MIGRATSIYA_USER)


settings = Settings()

# Bazadagi barcha vaqtlar UTC'da saqlanadi (CURRENT_TIMESTAMP ham UTC beradi).
# Flutter ko'rsatishda Toshkent vaqtiga (+05:00) o'giradi. Offline sinxronizatsiya uchun bu muhim.
DB_INIT_COMMAND = "SET time_zone = '+00:00'"
