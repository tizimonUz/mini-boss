"""Himoya qatlami: xavfsizlik sarlavhalari, so'rov hajmi, xatoliklarni xavfsiz qaytarish, fon tozalovchisi."""
import time
from datetime import timedelta

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.exc import OperationalError

from app.database import SessionLocal, engine, get_db
from app.main import app
from app.models import Foydalanuvchi, KirishSessiyasi
from app.models.enums import Rol
from app.services.tozalash import bir_marta_tozala
from app.utils.deps import kirish_limiti
from app.utils.security import hozir, parol_hash
from tests.yordamchi import t, tekshir, xulosa

TEL = "+998000000111"


async def tozala():
    async with SessionLocal() as db:
        await db.execute(delete(Foydalanuvchi).where(Foydalanuvchi.telefon == TEL))
        await db.commit()


async def _kutilmagan():
    raise RuntimeError("ichki maxfiy tafsilot: jadval=foydalanuvchilar parol=123")


async def main():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t") as c:
        print("--- Xavfsizlik sarlavhalari ---")
        r = t("/health", await c.get("/health"), 200)
        for k, v in [("x-content-type-options", "nosniff"), ("x-frame-options", "DENY"), ("referrer-policy", "no-referrer"),
                     ("cache-control", "no-store"), ("content-security-policy", "default-src 'none'; frame-ancestors 'none'")]:
            tekshir(f"{k}: {r.headers.get(k)}", r.headers.get(k) == v)
        tekshir("HTTP'da HSTS yo'q (faqat HTTPS'da qo'yiladi)", "strict-transport-security" not in r.headers)
        r_https = await httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://t").get("/health")
        tekshir("HTTPS'da HSTS bor", "strict-transport-security" in r_https.headers)
        r = await c.get("/auth/men")
        tekshir("401 javobida ham sarlavhalar bor", r.status_code == 401 and r.headers.get("x-frame-options") == "DENY")

        print("--- So'rov hajmi ---")
        r = t("9 MB so'rov (chegara 8 MB)", await c.post("/auth/kirish", content=b"x" * (9 * 1024 * 1024), headers={"content-type": "application/json"}), 413)
        tekshir(f"xabar: {r.json()['detail']}", "МБ" in r.json()["detail"])

        print("--- Kutilmagan xato: ichki ma'lumot chiqmaydi ---")
        app.add_api_route("/_sinov_xato", _kutilmagan)
        try:
            r = t("kutilmagan xato", await c.get("/_sinov_xato"), 500)
        finally:
            app.router.routes = [x for x in app.router.routes if getattr(x, "path", "") != "/_sinov_xato"]
        tekshir(f"javob: {r.json()}", set(r.json()) == {"detail", "xato_id"})
        tekshir("ichki tafsilot (jadval, parol, RuntimeError) javobda yo'q", not any(s in r.text for s in ("maxfiy", "parol", "RuntimeError", "Traceback")))

        print("--- Baza ishlamay qolsa ---")
        async def ishlamaydi():
            raise OperationalError("SELECT 1", None, ConnectionRefusedError("Can't connect to MySQL server on 'localhost'"))
            yield  # noqa
        app.dependency_overrides[get_db] = ishlamaydi
        try:
            r = t("baza o'chiq: /health", await c.get("/health"), 503)
        finally:
            app.dependency_overrides.clear()
        tekshir(f"Retry-After: {r.headers.get('retry-after')}, MySQL tafsiloti yo'q", r.headers.get("retry-after") == "30" and "MySQL" not in r.text and "localhost" not in r.text)

    print("--- Fon tozalovchisi ---")
    async with SessionLocal() as db:
        f = Foydalanuvchi(fio="Sinov himoya", telefon=TEL, parol_hash=parol_hash("sinov_parol_123"), rol=Rol.tikuvchi)
        db.add(f)
        await db.flush()
        db.add_all([
            KirishSessiyasi(foydalanuvchi_id=f.id, token_hash="a" * 64, tugash_vaqti=hozir() - timedelta(days=40)),  # eski
            KirishSessiyasi(foydalanuvchi_id=f.id, token_hash="b" * 64, tugash_vaqti=hozir() + timedelta(days=20),
                            bekor_qilingan=hozir() - timedelta(days=45)),                                         # eski bekor
            KirishSessiyasi(foydalanuvchi_id=f.id, token_hash="c" * 64, tugash_vaqti=hozir() + timedelta(days=20)),  # amaldagi
            KirishSessiyasi(foydalanuvchi_id=f.id, token_hash="d" * 64, tugash_vaqti=hozir() - timedelta(days=5)),   # yaqinda tugagan
        ])
        await db.commit()
        fid = f.id
    kirish_limiti._urinishlar["10.0.0.1"].append(time.monotonic() - 3600)
    kirish_limiti._urinishlar["10.0.0.2"].append(time.monotonic())
    await bir_marta_tozala()
    async with SessionLocal() as db:
        qolgan = sorted((await db.execute(select(KirishSessiyasi.token_hash).where(KirishSessiyasi.foydalanuvchi_id == fid))).scalars())
    tekshir(f"30 kundan eski sessiyalar o'chdi, qolganlari: {[x[0] for x in qolgan]}", [x[0] for x in qolgan] == ["c", "d"])
    tekshir("rate-limit: eski IP xotiradan o'chdi, yangisi qoldi", "10.0.0.1" not in kirish_limiti._urinishlar and "10.0.0.2" in kirish_limiti._urinishlar)
    kirish_limiti._urinishlar.clear()


async def test_himoya():
    try:
        await main()
    finally:
        await tozala()
        await engine.dispose()
    xulosa()
