"""Zaxira (backup) uchun FAQAT O'QIY OLADIGAN MySQL foydalanuvchisini yaratish (bir marta).

Ishga tushirish:  .venv\\Scripts\\python -m app.zaxira_foydalanuvchi_yarat

- `mini_boss_zaxira` yaratiladi (bor bo'lsa, paroli yangilanadi), tasodifiy kuchli parol bilan.
- Huquqlari: SELECT, SHOW VIEW, TRIGGER, LOCK TABLES, EVENT. Hech narsani o'zgartira olmaydi.
  (TRIGGER huquqi faqat audit jurnali triggerlarini zaxiraga yozib olish uchun kerak.)
- Root ma'lumotlari .env dagi MIGRATSIYA_DB_USER/PASSWORD dan olinadi.
- `.env` ga ZAXIRA_DB_USER / ZAXIRA_DB_PASSWORD yoziladi. Parol ekranga chiqmaydi.
"""
import secrets
import string

import pymysql

from app.database.config import settings
from app.db_foydalanuvchi_yarat import ENV, HOSTLAR, _env_yoz

ZAXIRA_USER = "mini_boss_zaxira"
BAZALAR = (settings.DB_NAME, f"{settings.DB_NAME}_test")


def main() -> None:
    admin_user, admin_parol = settings.MIGRATSIYA_USER
    parol = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(32))

    ulanish = pymysql.connect(host=settings.DB_HOST, port=settings.DB_PORT, user=admin_user, password=admin_parol)
    with ulanish.cursor() as c:
        for host in HOSTLAR:
            c.execute("CREATE USER IF NOT EXISTS %s@%s IDENTIFIED BY %s", (ZAXIRA_USER, host, parol))
            c.execute("ALTER USER %s@%s IDENTIFIED BY %s", (ZAXIRA_USER, host, parol))
            for baza in BAZALAR:
                c.execute(
                    f"GRANT SELECT, SHOW VIEW, TRIGGER, LOCK TABLES, EVENT ON `{baza}`.* TO %s@%s",
                    (ZAXIRA_USER, host),
                )
        c.execute("SHOW GRANTS FOR %s@'localhost'", (ZAXIRA_USER,))
        huquqlar = [r[0] for r in c.fetchall()]
    ulanish.commit()
    ulanish.close()

    matn = ENV.read_text(encoding="utf-8-sig")
    matn = _env_yoz(matn, "ZAXIRA_DB_USER", ZAXIRA_USER)
    matn = _env_yoz(matn, "ZAXIRA_DB_PASSWORD", parol)
    ENV.write_text(matn, encoding="utf-8")

    print(f"Tayyor. '{ZAXIRA_USER}' yaratildi, huquqlari:")
    for h in huquqlar:
        print("  ", h)
    print(".env yangilandi (ZAXIRA_DB_USER / ZAXIRA_DB_PASSWORD).")


if __name__ == "__main__":
    main()
