"""Foydalanuvchilar va bo'limlar API'sini rollar bo'yicha sinash. Oxirida hamma sinov ma'lumotlari o'chiriladi."""
import asyncio

import httpx
from sqlalchemy import delete

from app.database import SessionLocal, engine
from app.main import app
from app.models import Bolim, Foydalanuvchi
from app.models.enums import Rol
from app.utils.deps import kirish_limiti
from app.utils.security import parol_hash

from tests.yordamchi import t, tekshir, xulosa

P = "sinov_parol_123"
BOSHLIQ = "+998000000001"
BOSHQ = "+998000000002"
ISHCHI1 = "+998000000003"
ISHCHI2 = "+998000000004"
SOTUVCHI = "+998000000005"
ADMIN = "+998000000006"


async def tozala():
    async with SessionLocal() as db:
        await db.execute(delete(Foydalanuvchi).where(
            Foydalanuvchi.telefon.like("+998000000%") | Foydalanuvchi.fio.like("Sinov%")))  # telefonsiz tikuvchilar ham
        await db.execute(delete(Bolim).where(Bolim.nomi.like("Sinov%")))
        await db.commit()


async def main():
    await tozala()
    async with SessionLocal() as db:
        db.add(Foydalanuvchi(fio="Sinov Boshliq", telefon=BOSHLIQ, parol_hash=parol_hash(P), rol=Rol.bos))
        await db.commit()

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        async def kir(tel):
            kirish_limiti._urinishlar.clear()
            r = await c.post("/auth/kirish", json={"telefon": tel, "parol": P})
            return {"Authorization": f"Bearer {r.json()['access_token']}"}

        hb = await kir(BOSHLIQ)
        print("--- Bo'limlar (boshliq) ---")
        b1 = t("bo'lim qo'shish", await c.post("/bolimlar", json={"nomi": "Sinov Bichuv", "tartib": 1}, headers=hb), 201).json()["id"]
        b2 = t("bo'lim qo'shish 2", await c.post("/bolimlar", json={"nomi": "Sinov Tikuv", "tartib": 2}, headers=hb), 201).json()["id"]
        t("takror nom", await c.post("/bolimlar", json={"nomi": "Sinov Bichuv"}, headers=hb), 409)
        t("bo'lim tahrir", await c.put(f"/bolimlar/{b2}", json={"tartib": 5}, headers=hb), 200)

        print("--- Foydalanuvchi qo'shish (boshliq) ---")
        qid = t("boshqaruvchi qo'shish", await c.post("/foydalanuvchilar", json={"fio": "Sinov Dilfuza", "telefon": BOSHQ, "parol": P, "rol": "boshqaruvchi"}, headers=hb), 201).json()["id"]
        r = t("tikuvchi 1 (Bichuv), telefon bilan, parolsiz", await c.post("/foydalanuvchilar", json={"fio": "Sinov Malika", "telefon": ISHCHI1, "rol": "tikuvchi", "bolim_id": b1}, headers=hb), 201)
        i1 = r.json()["id"]
        r = t("tikuvchi 2 (Tikuv), telefonsiz ham bo'ladi", await c.post("/foydalanuvchilar", json={"fio": "Sinov Dilnoza", "rol": "tikuvchi", "bolim_id": b2}, headers=hb), 201)
        i2 = r.json()["id"]
        tekshir("telefonsiz tikuvchi: telefon null", r.json()["telefon"] is None)
        t("tikuvchiga parol berish (ilovaga kirmaydi)", await c.post("/foydalanuvchilar", json={"fio": "Sinov X", "telefon": "+998000000098", "parol": P, "rol": "tikuvchi", "bolim_id": b1}, headers=hb), 422)
        t("boshqaruvchi parolsiz", await c.post("/foydalanuvchilar", json={"fio": "Sinov X", "telefon": "+998000000098", "rol": "boshqaruvchi"}, headers=hb), 422)
        t("sotuvchi telefonsiz", await c.post("/foydalanuvchilar", json={"fio": "Sinov X", "parol": P, "rol": "sotuvchi"}, headers=hb), 422)
        t("takror telefon", await c.post("/foydalanuvchilar", json={"fio": "Sinov X", "telefon": ISHCHI1, "rol": "tikuvchi", "bolim_id": b1}, headers=hb), 409)
        t("yo'q bo'lim", await c.post("/foydalanuvchilar", json={"fio": "Sinov X", "rol": "tikuvchi", "bolim_id": 999999}, headers=hb), 400)
        t("asosiy boshqaruvchi (admin) qo'shish", await c.post("/foydalanuvchilar", json={"fio": "Sinov Asosiy", "telefon": ADMIN, "parol": P, "rol": "admin"}, headers=hb), 201)
        t("bo'limni biriktirish [Bichuv]", await c.put(f"/foydalanuvchilar/{qid}/bolimlar", json={"bolim_idlar": [b1]}, headers=hb), 200)
        t("ishchiga bo'lim biriktirish", await c.put(f"/foydalanuvchilar/{i1}/bolimlar", json={"bolim_idlar": [b1]}, headers=hb), 400)

        t("sotuvchi qo'shish", await c.post("/foydalanuvchilar", json={"fio": "Sinov Sotuvchi", "telefon": SOTUVCHI, "parol": P, "rol": "sotuvchi"}, headers=hb), 201)
        t("tikuvchi bo'limsiz", await c.post("/foydalanuvchilar", json={"fio": "Sinov X", "telefon": "+998000000097", "rol": "tikuvchi"}, headers=hb), 422)
        t("adminga bo'lim biriktirib bo'lmaydi (u hammasini ko'radi)", await c.put(f"/foydalanuvchilar/{(await c.get('/foydalanuvchilar?rol=admin', headers=hb)).json()[0]['id']}/bolimlar", json={"bolim_idlar": [b1]}, headers=hb), 400)
        hq = await kir(BOSHQ)
        ha = await kir(ADMIN)

        print("--- Boshqaruvchi huquqlari ---")
        r = t("ro'yxat", await c.get("/foydalanuvchilar", headers=hq), 200)
        print("       ko'rganlari:", [x["fio"] for x in r.json()], "| telefon ko'rinadimi:", "telefon" in r.text)
        t("o'z bo'limi ishchilari", await c.get(f"/bolimlar/{b1}/ishchilar", headers=hq), 200)
        t("BEGONA bo'lim ishchilari", await c.get(f"/bolimlar/{b2}/ishchilar", headers=hq), 403)
        t("begona ishchi profili", await c.get(f"/foydalanuvchilar/{i2}", headers=hq), 404)
        t("foydalanuvchi qo'shishga urinish", await c.post("/foydalanuvchilar", json={"fio": "Sinov Y", "telefon": "+998000000098", "parol": P, "rol": "bos"}, headers=hq), 403)
        t("bo'lim qo'shishga urinish", await c.post("/bolimlar", json={"nomi": "Sinov Hack"}, headers=hq), 403)
        t("o'z bo'limlari", await c.get(f"/foydalanuvchilar/{qid}/bolimlar", headers=hq), 200)

        print("--- Asosiy boshqaruvchi (admin) ---")
        r = t("ro'yxat", await c.get("/foydalanuvchilar", headers=ha), 200)
        rollar = {x["id"]: x for x in r.json()}
        tekshir("admin hamma tikuvchi va boshqaruvchilarni ko'radi", {i1, i2, qid} <= set(rollar))
        bos_id = (await c.get("/auth/men", headers=hb)).json()["id"]
        tekshir("admin telefon ko'rmaydi, bosni ko'rmaydi", "telefon" not in r.text and bos_id not in rollar)
        t("admin: boshqa bo'lim ishchilari ham", await c.get(f"/bolimlar/{b2}/ishchilar", headers=ha), 200)
        t("admin: boshqaruvchi profili (qisqa)", await c.get(f"/foydalanuvchilar/{qid}", headers=ha), 200)
        t("admin: boshqaruvchining bo'limlari", await c.get(f"/foydalanuvchilar/{qid}/bolimlar", headers=ha), 200)
        t("admin: xodim qo'sha olmaydi", await c.post("/foydalanuvchilar", json={"fio": "Sinov Y", "rol": "tikuvchi", "bolim_id": b1}, headers=ha), 403)
        t("admin: tahrirlay olmaydi", await c.put(f"/foydalanuvchilar/{i1}", json={"fio": "Sinov Q"}, headers=ha), 403)

        print("--- Tikuvchi ilovaga kirmaydi ---")
        kirish_limiti._urinishlar.clear()
        t("tikuvchi login (telefoni bor)", await c.post("/auth/kirish", json={"telefon": ISHCHI1, "parol": P}), 401)

        print("--- Sotuvchi huquqlari ---")
        hs = await kir(SOTUVCHI)
        t("o'z profili (/auth/men)", await c.get("/auth/men", headers=hs), 200)
        t("xodimlar ro'yxati", await c.get("/foydalanuvchilar", headers=hs), 403)
        t("bo'limlar", await c.get("/bolimlar", headers=hs), 403)
        t("bo'lim ishchilari", await c.get(f"/bolimlar/{b1}/ishchilar", headers=hs), 403)
        t("tikuvchi profili", await c.get(f"/foydalanuvchilar/{i1}", headers=hs), 404)
        t("xodim qo'shish", await c.post("/foydalanuvchilar", json={"fio": "Sinov Z", "telefon": "+998000000096", "parol": P, "rol": "bos"}, headers=hs), 403)

        print("--- Bloklash va oxirgi boshliq himoyasi ---")
        me = (await c.get("/auth/men", headers=hb)).json()["id"]
        t("o'zini bloklash", await c.put(f"/foydalanuvchilar/{me}/bloklash", headers=hb), 400)
        sid = (await c.get("/auth/men", headers=hs)).json()["id"]
        t("sotuvchini bloklash", await c.put(f"/foydalanuvchilar/{sid}/bloklash", headers=hb), 200)
        t("bloklangan sotuvchining tokeni", await c.get("/auth/men", headers=hs), 401)
        kirish_limiti._urinishlar.clear()
        t("bloklangan sotuvchi login", await c.post("/auth/kirish", json={"telefon": SOTUVCHI, "parol": P}), 403)
        t("faollashtirish", await c.put(f"/foydalanuvchilar/{sid}/faollashtirish", headers=hb), 200)

        print("--- Rol o'zgarishi va parol tiklash ---")
        t("boshqaruvchini tikuvchi qilish", await c.put(f"/foydalanuvchilar/{qid}", json={"rol": "tikuvchi", "bolim_id": b2}, headers=hb), 200)
        t("eski token (rol o'zgardi)", await c.get("/auth/men", headers=hq), 401)
        kirish_limiti._urinishlar.clear()
        t("endi u ilovaga kira olmaydi", await c.post("/auth/kirish", json={"telefon": BOSHQ, "parol": P}), 401)
        r = t("biriktirishlar o'chdimi", await c.get(f"/foydalanuvchilar/{qid}/bolimlar", headers=hb), 200)
        tekshir("bo'limlar bo'shadi", r.json() == [])
        t("tikuvchini parolsiz sotuvchi qilish", await c.put(f"/foydalanuvchilar/{qid}", json={"rol": "sotuvchi"}, headers=hb), 400)
        t("telefonsiz tikuvchini sotuvchi qilish", await c.put(f"/foydalanuvchilar/{i2}", json={"rol": "sotuvchi"}, headers=hb), 400)
        t("avval parol berish", await c.put(f"/foydalanuvchilar/{qid}/parol", json={"yangi_parol": "yangi_parol_456"}, headers=hb), 204)
        t("keyin sotuvchi qilish", await c.put(f"/foydalanuvchilar/{qid}", json={"rol": "sotuvchi"}, headers=hb), 200)
        kirish_limiti._urinishlar.clear()
        r = t("yangi parol bilan kiradi", await c.post("/auth/kirish", json={"telefon": BOSHQ, "parol": "yangi_parol_456"}), 200)
        hq = {"Authorization": f"Bearer {r.json()['access_token']}"}
        t("parol tiklash", await c.put(f"/foydalanuvchilar/{qid}/parol", json={"yangi_parol": "yana_yangi_789"}, headers=hb), 204)
        t("tiklashdan keyin eski token", await c.get("/auth/men", headers=hq), 401)

        print("--- Bo'limni o'chirish ---")
        t("ishchisi bor bo'lim", await c.delete(f"/bolimlar/{b1}", headers=hb), 409)
        b3 = (await c.post("/bolimlar", json={"nomi": "Sinov Bo'sh"}, headers=hb)).json()["id"]
        t("bo'sh bo'lim", await c.delete(f"/bolimlar/{b3}", headers=hb), 204)


async def test_foydalanuvchilar():
    try:
        await main()
    finally:
        await tozala()
        await engine.dispose()
    xulosa()
