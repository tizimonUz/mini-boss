"""Auth oqimini to'liq sinash. Vaqtinchalik foydalanuvchi yaratiladi va oxirida o'chiriladi."""
import asyncio

import httpx
from sqlalchemy import delete

from app.database import SessionLocal, engine
from app.main import app
from app.models import Foydalanuvchi
from app.models.enums import Rol
from app.utils.deps import kirish_limiti
from app.utils.security import parol_hash

from tests.yordamchi import t, tekshir, xulosa

TEL = "+998000000001"
PAROL = "sinov_parol_123"


async def main():
    async with SessionLocal() as db:
        await db.execute(delete(Foydalanuvchi).where(Foydalanuvchi.telefon == TEL))
        db.add(Foydalanuvchi(fio="Sinov Boshliq", telefon=TEL, parol_hash=parol_hash(PAROL), rol=Rol.bos))
        await db.commit()

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            t("health", await c.get("/health"), 200)
            t("tokensiz /auth/men", await c.get("/auth/men"), 401)
            t("soxta token", await c.get("/auth/men", headers={"Authorization": "Bearer abc.def.ghi"}), 401)
            t("yo'q telefon", await c.post("/auth/kirish", json={"telefon": "+998000000009", "parol": "x"}), 401)
            t("noto'g'ri format", await c.post("/auth/kirish", json={"telefon": "12345", "parol": "x"}), 422)

            r = await c.post("/auth/kirish", json={"telefon": TEL, "parol": PAROL, "qurilma": "Sinov PC"})
            t("to'g'ri login", r, 200)
            tok = r.json()
            h = {"Authorization": f"Bearer {tok['access_token']}"}
            print("       rol:", tok["rol"], "| muddat:", tok["access_muddat_soniya"], "s")

            r = await c.get("/auth/men", headers=h)
            t("/auth/men", r, 200)
            tekshir("javobda parol_hash yo'q", "parol_hash" not in r.text)
            t("sessiyalar", await c.get("/auth/men/sessiyalar", headers=h), 200)

            r = await c.post("/auth/yangilash", json={"refresh_token": tok["refresh_token"]})
            t("token yangilash", r, 200)
            t2 = r.json()
            t("ESKI refresh qayta ishlatish", await c.post("/auth/yangilash", json={"refresh_token": tok["refresh_token"]}), 401)

            h2 = {"Authorization": f"Bearer {t2['access_token']}"}
            t("chiqish", await c.post("/auth/chiqish", headers=h2), 204)
            t("chiqqandan keyin access token", await c.get("/auth/men", headers=h2), 401)
            t("chiqqandan keyin refresh", await c.post("/auth/yangilash", json={"refresh_token": t2["refresh_token"]}), 401)

            kirish_limiti._urinishlar.clear()
            print("--- 5 marta xato parol ---")
            for i in range(5):
                r = await c.post("/auth/kirish", json={"telefon": TEL, "parol": "xato_parol"})
            t("5-xato urinish", r, 401)
            t("bloklangandan keyin TO'G'RI parol", await c.post("/auth/kirish", json={"telefon": TEL, "parol": PAROL}), 423)

            kirish_limiti._urinishlar.clear()
            print("--- rate limit (daqiqasiga 10 ta) ---")
            kodlar = [(await c.post("/auth/kirish", json={"telefon": "+998000000009", "parol": "x"})).status_code for _ in range(11)]
            print("       kodlar:", kodlar)
            tekshir("11-urinish 429", kodlar[-1] == 429)
    finally:
        async with SessionLocal() as db:
            await db.execute(delete(Foydalanuvchi).where(Foydalanuvchi.telefon == TEL))
            await db.commit()
        await engine.dispose()
        print("Sinov foydalanuvchisi o'chirildi.")


async def test_auth():
    await main()
    xulosa()
