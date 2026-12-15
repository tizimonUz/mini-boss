from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings, SettingsConfigDict

# O'zbekistonda yozgi vaqt yo'q, shuning uchun qat'iy +05:00 ishlatiladi.
TASHKENT = timezone(timedelta(hours=5), "Asia/Tashkent")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    env: str = "dev"
    db_host: str = "127.0.0.1"
    db_port: int = 3306
    db_user: str
    db_password: str
    db_name: str

    secret_key: str
    access_minutes: int = 15
    refresh_days: int = 30
    login_max_attempts: int = 5
    login_block_minutes: int = 15
    bcrypt_rounds: int = 12

    cors_origins: str = ""
    media_dir: str = "media"
    media_url: str = "/media"
    log_dir: str = "logs"

    cbu_url_date: str = "https://cbu.uz/uz/arkhiv-kursov-valyut/json/USD/{date}/"
    cbu_url_today: str = "https://cbu.uz/uz/arkhiv-kursov-valyut/json/"
    cbu_timeout: float = 5.0

    seed_boss_phone: str = "900000000"
    seed_boss_password: str = ""

    backup_dir: str = "backups"
    backup_keep_days: int = 14
    mysqldump_path: str = "mysqldump"

    # Telegram bot (kunlik hisobot boshliqqa). Bo'sh bo'lsa bot ishlamaydi.
    telegram_bot_token: str = ""
    telegram_report_hour: int = 21
    telegram_report_minute: int = 0
    # Ulangan boshliq chatlari (bazaga emas, shu faylga yoziladi).
    telegram_links_file: str = "telegram_links.json"

    @property
    def db_url(self) -> str:
        return (
            f"mysql+pymysql://{quote_plus(self.db_user)}:{quote_plus(self.db_password)}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}?charset=utf8mb4"
        )

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()


def now() -> datetime:
    """Toshkent vaqti (bazada tz'siz saqlanadi)."""
    return datetime.now(TASHKENT).replace(tzinfo=None, microsecond=0)


def today() -> date:
    return datetime.now(TASHKENT).date()
