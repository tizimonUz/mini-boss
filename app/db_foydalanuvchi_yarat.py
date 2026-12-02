"""Ilova uchun cheklangan MySQL foydalanuvchisini yaratish (bir marta, root bilan).

Ishga tushirish:  .venv\\Scripts\\python -m app.db_foydalanuvchi_yarat

Nima qiladi:
1. `mini_boss_api` foydalanuvchisini yaratadi (bor bo'lsa, parolini yangilaydi), tasodifiy kuchli parol bilan.
2. Unga FAQAT SELECT, INSERT, UPDATE, DELETE beradi (mini_boss va mini_boss_test bazalarida).
   DROP, ALTER, CREATE, GRANT yo'q: ilova buzib kirilsa ham jadvallarni o'chira olmaydi.
   (Audit jurnalini o'zgartirish/o'chirishni trigger baribir taqiqlaydi.)
3. `.env` ni yangilaydi: ilova shu foydalanuvchi bilan ishlaydi, hozirgi (root) ma'lumotlari esa
   MIGRATSIYA_DB_USER / MIGRATSIYA_DB_PASSWORD ga ko'chadi — faqat `alembic upgrade` uchun.
Parol ekranga chiqarilmaydi, faqat .env ga yoziladi.
"""
import re
import secrets
import string
from pathlib import Path

import pymysql

from app.database.config import settings

API_USER = "mini_boss_api"
HOSTLAR = ("localhost", "127.0.0.1")
BAZALAR = (settings.DB_NAME, f"{settings.DB_NAME}_test")
ENV = Path(__file__).resolve().parents[1] / ".env"


def _env_yoz(matn: str, kalit: str, qiymat: str) -> str:
    qator = f"{kalit}={qiymat}"
    if re.search(rf"^{kalit}=.*$", matn, flags=re.M):
        return re.sub(rf"^{kalit}=.*$", lambda _: qator, matn, flags=re.M)
    return matn.rstrip("\n") + f"\n{qator}\n"


def main() -> None:
    if settings.DB_USER == API_USER:
        print(f"Ilova allaqachon '{API_USER}' bilan ishlayapti. Qayta yaratish uchun avval .env da "
              "DB_USER/DB_PASSWORD ni root qilib qo'ying.")
        return
    admin_user, admin_parol = settings.DB_USER, settings.DB_PASSWORD
    parol = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(32))

    ulanish = pymysql.connect(host=settings.DB_HOST, port=settings.DB_PORT, user=admin_user, password=admin_parol)
    with ulanish.cursor() as c:
        for host in HOSTLAR:
            c.execute("CREATE USER IF NOT EXISTS %s@%s IDENTIFIED BY %s", (API_USER, host, parol))
            c.execute("ALTER USER %s@%s IDENTIFIED BY %s", (API_USER, host, parol))
            for baza in BAZALAR:
                c.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON `{baza}`.* TO %s@%s", (API_USER, host))
        c.execute("SHOW GRANTS FOR %s@'localhost'", (API_USER,))
        huquqlar = [r[0] for r in c.fetchall()]
    ulanish.commit()
    ulanish.close()

    matn = ENV.read_text(encoding="utf-8-sig")
    matn = _env_yoz(matn, "MIGRATSIYA_DB_USER", admin_user)
    matn = _env_yoz(matn, "MIGRATSIYA_DB_PASSWORD", admin_parol)
    matn = _env_yoz(matn, "DB_USER", API_USER)
    matn = _env_yoz(matn, "DB_PASSWORD", parol)
    ENV.write_text(matn, encoding="utf-8")

    print(f"Tayyor. '{API_USER}' yaratildi, huquqlari:")
    for h in huquqlar:
        print("  ", h)
    print(f".env yangilandi: ilova '{API_USER}' bilan, migratsiyalar '{admin_user}' bilan ishlaydi.")


if __name__ == "__main__":
    main()
