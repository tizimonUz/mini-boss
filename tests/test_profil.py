"""Xodim profili: o'zi nimani o'zgartira oladi, nimani faqat bos. Profil rasmi. Sinov ma'lumotlari oxirida o'chiriladi."""
from io import BytesIO

import httpx
from PIL import Image
from sqlalchemy import delete, select

from app.database import SessionLocal, engine
from app.main import app
from app.models import Foydalanuvchi
from app.models.enums import Rol
from app.services.rasm import PAPKA, rasm_ochir
from app.utils.deps import kirish_limiti
from app.utils.security import parol_hash

from tests.yordamchi import t, tekshir, xulosa

P = "sinov_parol_123"
TEL = {"bos": "+998000000071", "admin": "+998000000072", "sot": "+998000000073", "bsh": "+998000000074"}


def rasm_bayt() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (600, 600), (20, 120, 200)).save(buf, "PNG")
    return buf.getvalue()


def disk(url: str | None) -> bool:
    return bool(url) and (PAPKA / url.removeprefix("/rasmlar/")).is_file()


async def tozala():
    async with SessionLocal() as db:
        q = select(Foydalanuvchi.rasm).where(Foydalanuvchi.telefon.in_(TEL.values()))
        for (r,) in await db.execute(q):
            rasm_ochir(r)
        await db.execute(delete(Foydalanuvchi).where(Foydalanuvchi.telefon.in_(TEL.values())))
        await db.commit()


async def main():
    await tozala()
    async with SessionLocal() as db:
        u = {}
        for k, rol in {"bos": Rol.bos, "admin": Rol.admin, "sot": Rol.sotuvchi, "bsh": Rol.boshqaruvchi}.items():
            u[k] = Foydalanuvchi(fio=f"Sinov {k}", telefon=TEL[k], parol_hash=parol_hash(P), rol=rol)
            db.add(u[k])
        await db.commit()
        I = {k: v.id for k, v in u.items()}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        h = {}
        for k in TEL:
            kirish_limiti._urinishlar.clear()
            r = await c.post("/auth/kirish", json={"telefon": TEL[k], "parol": P})
            h[k] = {"Authorization": f"Bearer {r.json()['access_token']}"}

        print("--- Xodim o'z profilini o'zgartiradi ---")
        r = t("boshqaruvchi: ism, familiya, fio", await c.put("/auth/men", json={"ism": "Malika", "familiya": "Karimova", "fio": "Karimova Malika"}, headers=h["bsh"]), 200)
        j = r.json()
        tekshir("o'zgarishlar saqlandi", j["ism"] == "Malika" and j["familiya"] == "Karimova" and j["fio"] == "Karimova Malika")
        r = t("sotuvchi: faqat ism", await c.put("/auth/men", json={"ism": "Aziz"}, headers=h["sot"]), 200)
        tekshir("familiya bo'sh qoldi (majburiy emas)", r.json()["ism"] == "Aziz" and r.json()["familiya"] is None)
        r = t("boshqaruvchi: familiyani tozalash (null)", await c.put("/auth/men", json={"familiya": None}, headers=h["bsh"]), 200)
        tekshir("familiya tozalandi, ism qoldi", r.json()["familiya"] is None and r.json()["ism"] == "Malika")
        r = t("boshqaruvchi: tug'ilgan sana, manzil, qo'shimcha telefon", await c.put("/auth/men", json={
            "tugilgan_sana": "1995-03-08", "manzil": "Тошкент ш., Чилонзор 5", "qoshimcha_telefon": "+998901234567"}, headers=h["bsh"]), 200)
        j = r.json()
        tekshir("shaxsiy ma'lumotlar saqlandi", j["tugilgan_sana"] == "1995-03-08" and j["manzil"] == "Тошкент ш., Чилонзор 5" and j["qoshimcha_telefon"] == "+998901234567")
        t("xorijiy qo'shimcha raqam", await c.put("/auth/men", json={"qoshimcha_telefon": "+79161234567"}, headers=h["bsh"]), 200)
        t("kelajakdagi tug'ilgan sana", await c.put("/auth/men", json={"tugilgan_sana": "2099-01-01"}, headers=h["bsh"]), 422)
        t("juda eski tug'ilgan sana", await c.put("/auth/men", json={"tugilgan_sana": "1800-01-01"}, headers=h["bsh"]), 422)
        t("noto'g'ri qo'shimcha raqam", await c.put("/auth/men", json={"qoshimcha_telefon": "abc123"}, headers=h["bsh"]), 422)
        t("juda uzun manzil", await c.put("/auth/men", json={"manzil": "x" * 256}, headers=h["bsh"]), 422)
        r = t("manzil va sanani tozalash (null)", await c.put("/auth/men", json={"manzil": None, "tugilgan_sana": None}, headers=h["bsh"]), 200)
        tekshir("tozalandi, qo'shimcha raqam qoldi", r.json()["manzil"] is None and r.json()["tugilgan_sana"] is None and r.json()["qoshimcha_telefon"] == "+79161234567")
        r = await c.post("/auth/kirish", json={"telefon": "+79161234567", "parol": P})
        tekshir(f"qo'shimcha raqam login EMAS: {r.status_code}", r.status_code in (401, 422))
        t("fio ni bo'sh qilish mumkin emas", await c.put("/auth/men", json={"fio": None}, headers=h["bsh"]), 422)
        t("juda uzun ism", await c.put("/auth/men", json={"ism": "A" * 51}, headers=h["bsh"]), 422)

        print("--- O'zi o'zgartira OLMAYDIGANLAR ---")
        for maydon, qiymat in [("telefon", "+998000000079"), ("rol", "bos"), ("bolim_id", 1),
                               ("belgilangan_oylik", "9999999"), ("faol", True), ("parol", "yangi_parol_123")]:
            t(f"boshqaruvchi o'z '{maydon}'ini o'zgartirishga urinish", await c.put("/auth/men", json={maydon: qiymat}, headers=h["bsh"]), 422)
        r = await c.get("/auth/men", headers=h["bsh"])
        tekshir("telefon va rol o'zgarmadi", r.json()["telefon"] == TEL["bsh"] and r.json()["rol"] == "boshqaruvchi")
        t("admin boshqa xodimni tahrirlashga urinish", await c.put(f"/foydalanuvchilar/{I['bsh']}", json={"telefon": "+998000000078"}, headers=h["admin"]), 403)
        t("boshqaruvchi boshqa xodimni tahrirlashga urinish", await c.put(f"/foydalanuvchilar/{I['sot']}", json={"ism": "X"}, headers=h["bsh"]), 403)

        print("--- Bos hamma narsani o'zgartiradi ---")
        r = t("bos: sotuvchining telefoni va familiyasi", await c.put(f"/foydalanuvchilar/{I['sot']}", json={"telefon": "+998000000075", "familiya": "Aliyeva"}, headers=h["bos"]), 200)
        r = t("bos: sotuvchiga tug'ilgan sana va manzil", await c.put(f"/foydalanuvchilar/{I['sot']}", json={"tugilgan_sana": "1990-12-31", "manzil": "Самарқанд"}, headers=h["bos"]), 200)
        tekshir("bos shaxsiy ma'lumotni o'zgartirdi", r.json()["tugilgan_sana"] == "1990-12-31" and r.json()["manzil"] == "Самарқанд")
        r = await c.get(f"/foydalanuvchilar/{I['sot']}", headers=h["bos"])
        tekshir("bos ham ko'radi", r.json()["manzil"] == "Самарқанд")
        r = t("bos: sotuvchining telefoni (qayta)", await c.put(f"/foydalanuvchilar/{I['sot']}", json={"telefon": "+998000000075", "familiya": "Aliyeva"}, headers=h["bos"]), 200)
        tekshir("bos o'zgartirdi", r.json()["telefon"] == "+998000000075" and r.json()["familiya"] == "Aliyeva")
        kirish_limiti._urinishlar.clear()
        t("eski raqam bilan kirib bo'lmaydi", await c.post("/auth/kirish", json={"telefon": TEL["sot"], "parol": P}), 401)
        t("yangi raqam bilan kiradi", await c.post("/auth/kirish", json={"telefon": "+998000000075", "parol": P}), 200)
        t("bos: o'zgartirishni qaytarish", await c.put(f"/foydalanuvchilar/{I['sot']}", json={"telefon": TEL["sot"]}, headers=h["bos"]), 200)
        r = t("bos: yangi xodim ism/familiya bilan", await c.post("/foydalanuvchilar", json={
            "fio": "Sinov Yangi", "ism": "Yangi", "familiya": "Xodim", "telefon": "+998000000076", "parol": P, "rol": "sotuvchi"}, headers=h["bos"]), 201)
        tekshir("yangi xodimda ism/familiya bor", r.json()["ism"] == "Yangi" and r.json()["familiya"] == "Xodim")
        async with SessionLocal() as db:
            await db.execute(delete(Foydalanuvchi).where(Foydalanuvchi.telefon == "+998000000076"))
            await db.commit()

        print("--- Profil rasmi ---")
        fayl = {"fayl": ("men.png", rasm_bayt(), "image/png")}
        r = t("boshqaruvchi: o'z rasmini yuklash", await c.put("/auth/men/rasm", files=fayl, headers=h["bsh"]), 200)
        url = r.json()["rasm_url"]
        tekshir(f"URL'lar bor, ichki kalit yo'q: {url}", url and r.json()["rasm_kichik_url"] and "rasm" not in r.json() and disk(url))
        t("sotuvchi boshqaruvchi rasmini ko'ra oladi (kirgan bo'lsa)", await c.get(url, headers=h["sot"]), 200)
        t("tokensiz rasm yo'q", await c.get(url), 401)
        t("boshqaruvchi boshqa xodimga rasm qo'yishga urinish", await c.put(f"/foydalanuvchilar/{I['sot']}/rasm", files=fayl, headers=h["bsh"]), 403)
        t("admin xodimga rasm qo'yishga urinish", await c.put(f"/foydalanuvchilar/{I['bsh']}/rasm", files=fayl, headers=h["admin"]), 403)
        r = t("bos: boshqaruvchi rasmini almashtirish", await c.put(f"/foydalanuvchilar/{I['bsh']}/rasm", files=fayl, headers=h["bos"]), 200)
        tekshir("eski fayl o'chdi, yangisi bor", not disk(url) and disk(r.json()["rasm_url"]))
        url = r.json()["rasm_url"]
        t("boshqaruvchi: o'z rasmini o'chirish", await c.delete("/auth/men/rasm", headers=h["bsh"]), 204)
        tekshir("fayl diskdan o'chdi", not disk(url))
        t("rasmi yo'q: qayta o'chirish", await c.delete("/auth/men/rasm", headers=h["bsh"]), 404)
        t("bos: yo'q xodim rasmi", await c.put("/foydalanuvchilar/99999999/rasm", files=fayl, headers=h["bos"]), 404)


async def test_profil():
    try:
        await main()
    finally:
        await tozala()
        await engine.dispose()
    xulosa()
