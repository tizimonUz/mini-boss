"""Sotuv oynasi backendini sinash. Barcha sinov ma'lumotlari oxirida o'chiriladi."""
import asyncio
import uuid
from datetime import timedelta

import httpx
from sqlalchemy import delete, select, update

from app.database import SessionLocal, engine
from app.main import app
from app.models import Bolim, Foydalanuvchi, IshYozuvi, MahsulotTuri, Mijoz, Model, Rang, Razmer, Sotuv
from app.models.enums import Rol
from app.utils.deps import kirish_limiti
from app.utils.security import bugun, parol_hash

from tests.yordamchi import t, tekshir, xulosa

P = "sinov_parol_123"
TEL = {"bos": "+998000000011", "admin": "+998000000012", "sot1": "+998000000013",
       "sot2": "+998000000014", "tik": "+998000000015"}


async def tozala():
    async with SessionLocal() as db:
        idlar = select(Foydalanuvchi.id).where(Foydalanuvchi.telefon.like("+998000000%"))
        await db.execute(delete(Sotuv).where(Sotuv.bergan_id.in_(idlar)))
        await db.execute(delete(IshYozuvi).where(IshYozuvi.yozgan_id.in_(idlar)))
        await db.execute(delete(Mijoz).where(Mijoz.nomi.like("Sinov%")))
        for j in (Model, MahsulotTuri, Rang, Razmer):
            await db.execute(delete(j).where(j.nomi.like("Sinov%")))
        await db.execute(delete(Foydalanuvchi).where(Foydalanuvchi.telefon.like("+998000000%")))
        await db.execute(delete(Bolim).where(Bolim.nomi.like("Sinov%")))
        await db.commit()


async def main():
    await tozala()
    async with SessionLocal() as db:
        yakuniy = Bolim(nomi="Sinov Qadoqlash", yakuniy_bosqich=True)
        oraliq = Bolim(nomi="Sinov Bichuv", yakuniy_bosqich=False)
        db.add_all([yakuniy, oraliq])
        await db.flush()
        rollar = {"bos": Rol.bos, "admin": Rol.boshqaruvchi, "sot1": Rol.sotuvchi, "sot2": Rol.sotuvchi, "tik": Rol.tikuvchi}
        fl = {}
        for k, rol in rollar.items():
            fl[k] = Foydalanuvchi(fio=f"Sinov {k}", telefon=TEL[k], parol_hash=parol_hash(P), rol=rol,
                                  bolim_id=yakuniy.id if rol == Rol.tikuvchi else None)
            db.add(fl[k])
        await db.commit()
        yakuniy_id, oraliq_id, tik_id = yakuniy.id, oraliq.id, fl["tik"].id

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        h = {}
        for k in TEL:
            if k.startswith("tik"):
                continue  # tikuvchi ilovaga kirmaydi
            kirish_limiti._urinishlar.clear()
            r = await c.post("/auth/kirish", json={"telefon": TEL[k], "parol": P})
            h[k] = {"Authorization": f"Bearer {r.json()['access_token']}"}

        print("--- Ma'lumotnomalar ---")
        mid = t("bos: model qo'shish", await c.post("/modellar", json={"nomi": "Sinov Futbolka"}, headers=h["bos"]), 201).json()["id"]
        tid = t("bos: tur qo'shish", await c.post("/mahsulot-turlari", json={"nomi": "Sinov Erkak"}, headers=h["bos"]), 201).json()["id"]
        rid = t("bos: rang qo'shish", await c.post("/ranglar", json={"nomi": "Sinov Qora", "hex_kod": "#000000"}, headers=h["bos"]), 201).json()["id"]
        zid = t("bos: razmer qo'shish", await c.post("/razmerlar", json={"nomi": "Sinov XL", "tartib": 4}, headers=h["bos"]), 201).json()["id"]
        t("takror model nomi", await c.post("/modellar", json={"nomi": "Sinov Futbolka"}, headers=h["bos"]), 409)
        t("noto'g'ri rang kodi", await c.post("/ranglar", json={"nomi": "Sinov X", "hex_kod": "qora"}, headers=h["bos"]), 422)
        t("sotuvchi: model qo'shish", await c.post("/modellar", json={"nomi": "Sinov Hack"}, headers=h["sot1"]), 403)
        t("sotuvchi: ma'lumotnomalarni ko'rish", await c.get("/malumotnomalar", headers=h["sot1"]), 200)

        # Ombor kirimi: yakuniy bo'limda 60 ta, oraliq bo'limda 10 ta (bu hisobga kirmasligi kerak)
        async with SessionLocal() as db:
            for bolim, soni in ((yakuniy_id, 60), (oraliq_id, 10)):
                db.add(IshYozuvi(sana=bugun(), ishchi_id=tik_id, bolim_id=bolim, model_id=mid, tur_id=tid,
                                 rang_id=rid, razmer_id=zid, soni=soni, yozgan_id=tik_id))
            await db.commit()

        async def qoldiq():
            r = await c.get(f"/ombor/tayyor-mahsulot?model_id={mid}", headers=h["bos"])
            return sum(x["qoldiq"] for x in r.json())

        print("--- Ombor qoldig'i ---")
        r = t("sotuvchi: tayyor mahsulot", await c.get(f"/ombor/tayyor-mahsulot?model_id={mid}", headers=h["sot1"]), 200)
        tekshir(f"qoldiq 60 (faqat yakuniy bo'lim hisoblandi): {r.json()}", await qoldiq() == 60)

        print("--- Mijozlar ---")
        mu = str(uuid.uuid4())
        mjz = t("sotuvchi: yangi mijoz", await c.post("/mijozlar", json={"uuid": mu, "nomi": "Sinov Do'kon Chilonzor", "telefon": "+998901112233"}, headers=h["sot1"]), 201).json()
        r = t("xuddi shu uuid qayta (offline takror)", await c.post("/mijozlar", json={"uuid": mu, "nomi": "Sinov Do'kon Chilonzor"}, headers=h["sot1"]), 201)
        tekshir("takror so'rovda yangi mijoz yaratilmadi", r.json()["id"] == mjz["id"])
        t("takror nom (boshqa uuid)", await c.post("/mijozlar", json={"nomi": "Sinov Do'kon Chilonzor"}, headers=h["sot1"]), 409)
        t("sotuvchi: mijozni tahrirlash", await c.put(f"/mijozlar/{mjz['id']}", json={"manzil": "x"}, headers=h["sot1"]), 403)
        r = t("qidiruv 'chilon'", await c.get("/mijozlar?qidiruv=Chilon", headers=h["sot2"]), 200)
        tekshir("qidiruv topdi", len(r.json()) == 1)

        print("--- Sotuv qo'shish ---")
        mahsulot = {"model_id": mid, "tur_id": tid, "rang_id": rid, "razmer_id": zid}
        su = str(uuid.uuid4())
        r = t("sotuvchi: 50 ta sotish (izoh, mijoz)", await c.post("/sotuvlar", json={**mahsulot, "uuid": su, "soni": 50, "mijoz_id": mjz["id"], "izoh": "Naqd, ertaga yana olib ketadi"}, headers=h["sot1"]), 201)
        s1 = r.json()
        tekshir("javobda narx YO'Q", "narx" not in s1 and "jami_summa" not in s1)
        tekshir(f"sana = bugun ({s1['sana']}), bergan = sotuvchi", s1["sana"] == bugun().isoformat())
        tekshir("qoldiq 10 ga tushdi", await qoldiq() == 10)
        r = t("xuddi shu uuid qayta (offline takror)", await c.post("/sotuvlar", json={**mahsulot, "uuid": su, "soni": 50}, headers=h["sot1"]), 201)
        tekshir("ikkinchi marta sotilmadi, qoldiq hamon 10", r.json()["id"] == s1["id"] and await qoldiq() == 10)
        t("omborda yo'q: 20 ta", await c.post("/sotuvlar", json={**mahsulot, "soni": 20}, headers=h["sot1"]), 400)
        t("sotuvchi narx yuborsa", await c.post("/sotuvlar", json={**mahsulot, "soni": 1, "narx": 1000}, headers=h["sot1"]), 403)
        kecha = (bugun() - timedelta(days=1)).isoformat()
        t("sotuvchi kechagi sana bilan", await c.post("/sotuvlar", json={**mahsulot, "soni": 1, "sana": kecha}, headers=h["sot1"]), 403)
        t("0 ta sotish", await c.post("/sotuvlar", json={**mahsulot, "soni": 0}, headers=h["sot1"]), 422)
        t("yo'q model", await c.post("/sotuvlar", json={**mahsulot, "model_id": 999999, "soni": 1}, headers=h["sot1"]), 400)

        print("--- Kim nimani ko'radi ---")
        r = t("sotuvchi2: sotuvlar ro'yxati", await c.get("/sotuvlar", headers=h["sot2"]), 200)
        tekshir("sotuvchi2 begona sotuvni ko'rmaydi", r.json() == [])
        t("sotuvchi2: begona sotuv", await c.get(f"/sotuvlar/{s1['id']}", headers=h["sot2"]), 404)
        t("sotuvchi2: begona sotuvni o'zgartirish", await c.put(f"/sotuvlar/{s1['id']}", json={"soni": 1}, headers=h["sot2"]), 404)
        r = t("bos: sotuvlar", await c.get("/sotuvlar", headers=h["bos"]), 200)
        tekshir("bos narx maydonini ko'radi", "narx" in r.json()[0])

        print("--- Tahrirlash ---")
        t("sotuvchi: 50 → 55", await c.put(f"/sotuvlar/{s1['id']}", json={"soni": 55}, headers=h["sot1"]), 200)
        t("sotuvchi: 55 → 70 (yetmaydi)", await c.put(f"/sotuvlar/{s1['id']}", json={"soni": 70}, headers=h["sot1"]), 400)
        t("sotuvchi: narx o'zgartirish", await c.put(f"/sotuvlar/{s1['id']}", json={"narx": 1}, headers=h["sot1"]), 403)
        r = t("bos: narx 25000", await c.put(f"/sotuvlar/{s1['id']}", json={"narx": "25000"}, headers=h["bos"]), 200)
        tekshir(f"jami_summa = 55 × 25000 = {r.json().get('jami_summa')}", float(r.json()["jami_summa"]) == 55 * 25000)
        r = await c.get(f"/sotuvlar/{s1['id']}", headers=h["sot1"])
        tekshir("narx qo'yilgandan keyin ham sotuvchiga ko'rinmaydi", "narx" not in r.json())

        print("--- Kechagi sotuv ---")
        async with SessionLocal() as db:
            await db.execute(update(Sotuv).where(Sotuv.id == s1["id"]).values(sana=bugun() - timedelta(days=1)))
            await db.commit()
        t("sotuvchi: kechagini o'zgartirish", await c.put(f"/sotuvlar/{s1['id']}", json={"soni": 1}, headers=h["sot1"]), 403)
        t("sotuvchi: kechagini o'chirish", await c.delete(f"/sotuvlar/{s1['id']}", headers=h["sot1"]), 403)
        t("bos: o'chirish", await c.delete(f"/sotuvlar/{s1['id']}", headers=h["bos"]), 204)
        tekshir("o'chirilgan sotuv omborga qaytdi (qoldiq 60)", await qoldiq() == 60)

        print("--- Bir vaqtda ikki sotuvchi 40 tadan (omborda 60) ---")
        r1, r2 = await asyncio.gather(
            c.post("/sotuvlar", json={**mahsulot, "soni": 40}, headers=h["sot1"]),
            c.post("/sotuvlar", json={**mahsulot, "soni": 40}, headers=h["sot2"]),
        )
        kodlar = sorted([r1.status_code, r2.status_code])
        tekshir(f"bittasi o'tdi, bittasi rad etildi: {kodlar}", kodlar == [201, 400])
        tekshir(f"qoldiq manfiy emas: {await qoldiq()}", await qoldiq() == 20)

        print("--- Ishlatilgan ma'lumotnoma ---")
        t("sotuvi bor modelni o'chirish", await c.delete(f"/modellar/{mid}", headers=h["bos"]), 409)
        t("o'rniga nofaol qilish", await c.put(f"/modellar/{mid}", json={"faol": False}, headers=h["bos"]), 200)
        t("nofaol modelni sotish", await c.post("/sotuvlar", json={**mahsulot, "soni": 1}, headers=h["sot1"]), 400)


async def test_sotuv():
    try:
        await main()
    finally:
        await tozala()
        await engine.dispose()
    xulosa()
