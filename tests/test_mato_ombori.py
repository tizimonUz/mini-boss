"""Mato ombori sinovi. Barcha sinov ma'lumotlari oxirida o'chiriladi."""
import asyncio
import uuid
from datetime import timedelta

import httpx
from sqlalchemy import delete, select, update

from app.database import SessionLocal, engine
from app.main import app
from app.models import Foydalanuvchi, Mato, MatoHarakati, Rang, YetkazibBeruvchi
from app.models.enums import Rol
from app.utils.deps import kirish_limiti
from app.utils.security import bugun, parol_hash

from tests.yordamchi import t, tekshir, xulosa

P = "sinov_parol_123"
TEL = {"bos": "+998000000041", "admin": "+998000000042", "admin2": "+998000000043",
       "sot": "+998000000044", "tik": "+998000000045"}


async def tozala():
    async with SessionLocal() as db:
        idlar = select(Foydalanuvchi.id).where(Foydalanuvchi.telefon.like("+998000000%"))
        await db.execute(delete(MatoHarakati).where(MatoHarakati.yaratgan_id.in_(idlar)))
        await db.execute(delete(Mato).where(Mato.nomi.like("Sinov%")))
        await db.execute(delete(YetkazibBeruvchi).where(YetkazibBeruvchi.nomi.like("Sinov%")))
        await db.execute(delete(Rang).where(Rang.nomi.like("Sinov%")))
        await db.execute(delete(Foydalanuvchi).where(Foydalanuvchi.telefon.like("+998000000%")))
        await db.commit()


async def main():
    await tozala()
    async with SessionLocal() as db:
        rang = Rang(nomi="Sinov Qora")
        db.add(rang)
        for k, rol in {"bos": Rol.bos, "admin": Rol.boshqaruvchi, "admin2": Rol.boshqaruvchi, "sot": Rol.sotuvchi, "tik": Rol.tikuvchi}.items():
            db.add(Foydalanuvchi(fio=f"Sinov {k}", telefon=TEL[k], parol_hash=parol_hash(P), rol=rol))
        await db.commit()
        rang_id = rang.id

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        h = {}
        for k in TEL:
            if k.startswith("tik"):
                continue  # tikuvchi ilovaga kirmaydi
            kirish_limiti._urinishlar.clear()
            r = await c.post("/auth/kirish", json={"telefon": TEL[k], "parol": P})
            h[k] = {"Authorization": f"Bearer {r.json()['access_token']}"}

        async def qoldiq(mato_id):
            r = await c.get("/ombor/mato-qoldigi", headers=h["bos"])
            return float(next(x["qoldiq"] for x in r.json() if x["mato_id"] == mato_id))

        print("--- Matolar va yetkazib beruvchilar ---")
        mid = t("admin: yangi mato 'Futer 3-ip' (kg)", await c.post("/matolar", json={"nomi": "Sinov Futer 3-ip", "olchov": "kg", "rang_id": rang_id}, headers=h["admin"]), 201).json()["id"]
        t("takror nom", await c.post("/matolar", json={"nomi": "Sinov Futer 3-ip"}, headers=h["admin"]), 409)
        t("noto'g'ri o'lchov", await c.post("/matolar", json={"nomi": "Sinov X", "olchov": "litr"}, headers=h["admin"]), 422)
        t("admin: matoni tahrirlash", await c.put(f"/matolar/{mid}", json={"nomi": "Sinov Y"}, headers=h["admin"]), 403)
        t("sotuvchi: matolar", await c.get("/matolar", headers=h["sot"]), 403)
        t("sotuvchi: mato qoldig'i", await c.get("/ombor/mato-qoldigi", headers=h["sot"]), 403)
        yid = t("admin: yetkazib beruvchi", await c.post("/yetkazib-beruvchilar", json={"nomi": "Sinov Textile LLC", "telefon": "+998901234567"}, headers=h["admin"]), 201).json()["id"]
        t("admin: yetkazuvchini o'chirish", await c.delete(f"/yetkazib-beruvchilar/{yid}", headers=h["admin"]), 403)

        print("--- Mato keldi ---")
        ku = str(uuid.uuid4())
        r = t("admin: 340 kg × 15 882.35 so'm", await c.post("/ombor/mato-kirim", json={"uuid": ku, "mato_id": mid, "miqdor": "340", "narx": "15882.35", "yetkazuvchi_id": yid, "izoh": "1-partiya"}, headers=h["admin"]), 201)
        k1 = r.json()
        tekshir(f"jami summani baza hisobladi: {k1['jami_summa']}", float(k1["jami_summa"]) == round(340 * 15882.35, 2))
        tekshir("yaratgan_id = admin, sana = bugun", k1["yaratgan_id"] and k1["sana"] == bugun().isoformat())
        r = t("xuddi shu uuid qayta (offline takror)", await c.post("/ombor/mato-kirim", json={"uuid": ku, "mato_id": mid, "miqdor": "340"}, headers=h["admin"]), 201)
        tekshir("ikki marta kirim qilinmadi", r.json()["id"] == k1["id"] and await qoldiq(mid) == 340)
        t("manfiy miqdor", await c.post("/ombor/mato-kirim", json={"mato_id": mid, "miqdor": "-5"}, headers=h["admin"]), 422)
        t("admin: kechagi sana bilan", await c.post("/ombor/mato-kirim", json={"mato_id": mid, "miqdor": "5", "sana": (bugun() - timedelta(days=1)).isoformat()}, headers=h["admin"]), 403)
        t("sotuvchi: kirim", await c.post("/ombor/mato-kirim", json={"mato_id": mid, "miqdor": "5"}, headers=h["sot"]), 403)

        print("--- Bichuvga va brak ---")
        b1 = t("admin: bichuvga 300 kg", await c.post("/ombor/bichuvga", json={"mato_id": mid, "miqdor": "300"}, headers=h["admin"]), 201).json()
        t("admin: brak 2.5 kg", await c.post("/ombor/brak", json={"mato_id": mid, "miqdor": "2.5", "izoh": "Dog'li"}, headers=h["admin"]), 201)
        tekshir(f"qoldiq 340 − 300 − 2.5 = {await qoldiq(mid)}", await qoldiq(mid) == 37.5)
        t("bichuvga 50 kg (37.5 bor)", await c.post("/ombor/bichuvga", json={"mato_id": mid, "miqdor": "50"}, headers=h["admin"]), 400)
        t("brak 40 kg (37.5 bor)", await c.post("/ombor/brak", json={"mato_id": mid, "miqdor": "40"}, headers=h["admin"]), 400)

        print("--- Bir vaqtda ikki admin 30 kg dan (37.5 bor) ---")
        r1, r2 = await asyncio.gather(
            c.post("/ombor/bichuvga", json={"mato_id": mid, "miqdor": "30"}, headers=h["admin"]),
            c.post("/ombor/bichuvga", json={"mato_id": mid, "miqdor": "30"}, headers=h["admin2"]),
        )
        kodlar = sorted([r1.status_code, r2.status_code])
        tekshir(f"bittasi o'tdi, bittasi rad etildi: {kodlar}", kodlar == [201, 400])
        tekshir(f"qoldiq manfiy emas: {await qoldiq(mid)}", await qoldiq(mid) == 7.5)

        print("--- Tahrir va o'chirish ---")
        t("admin: kirimni 340 → 300 (7.5 qoldi, 40 kamayadi)", await c.put(f"/ombor/mato-harakatlari/{k1['id']}", json={"miqdor": "300"}, headers=h["admin"]), 400)
        t("admin: kirimni 340 → 335", await c.put(f"/ombor/mato-harakatlari/{k1['id']}", json={"miqdor": "335"}, headers=h["admin"]), 200)
        t("admin: kirimni o'chirish (bichuvga berilgan)", await c.delete(f"/ombor/mato-harakatlari/{k1['id']}", headers=h["admin"]), 400)
        t("admin: bichuvga narx qo'yish", await c.put(f"/ombor/mato-harakatlari/{b1['id']}", json={"narx": "1"}, headers=h["admin"]), 400)
        t("admin: bichuvgani 300 → 290", await c.put(f"/ombor/mato-harakatlari/{b1['id']}", json={"miqdor": "290"}, headers=h["admin"]), 200)
        tekshir(f"qoldiq 335 − 290 − 2.5 − 30 = {await qoldiq(mid)}", await qoldiq(mid) == 12.5)
        t("admin2: adminning yozuvi", await c.put(f"/ombor/mato-harakatlari/{b1['id']}", json={"izoh": "x"}, headers=h["admin2"]), 404)
        r = t("admin2: harakatlar tarixi", await c.get("/ombor/mato-harakatlari", headers=h["admin2"]), 200)
        tekshir("admin2 faqat o'zinikini ko'radi", all(x["yaratgan_id"] != k1["yaratgan_id"] for x in r.json()))
        async with SessionLocal() as db:
            await db.execute(update(MatoHarakati).where(MatoHarakati.id == b1["id"]).values(sana=bugun() - timedelta(days=1)))
            await db.commit()
        t("admin: kechagi yozuvni o'zgartirish", await c.put(f"/ombor/mato-harakatlari/{b1['id']}", json={"miqdor": "280"}, headers=h["admin"]), 403)
        t("bos: kechagini o'chirish (mato qaytadi)", await c.delete(f"/ombor/mato-harakatlari/{b1['id']}", headers=h["bos"]), 204)
        tekshir(f"qoldiq 12.5 + 290 = {await qoldiq(mid)}", await qoldiq(mid) == 302.5)

        print("--- Inventarizatsiya ---")
        t("admin: tuzatish", await c.post("/ombor/tuzatish", json={"mato_id": mid, "haqiqiy_qoldiq": "300", "izoh": "Sanab chiqildi"}, headers=h["admin"]), 403)
        r = t("bos: sanaldi, haqiqatda 298.7 kg", await c.post("/ombor/tuzatish", json={"mato_id": mid, "haqiqiy_qoldiq": "298.7", "izoh": "Oylik inventarizatsiya"}, headers=h["bos"]), 201)
        tekshir(f"kamomad yozildi: {r.json()['miqdor']}", float(r.json()["miqdor"]) == -3.8)
        tekshir(f"qoldiq = {await qoldiq(mid)}", await qoldiq(mid) == 298.7)
        t("bos: xuddi shu qoldiq", await c.post("/ombor/tuzatish", json={"mato_id": mid, "haqiqiy_qoldiq": "298.7", "izoh": "Takror"}, headers=h["bos"]), 400)
        t("bos: izohsiz tuzatish", await c.post("/ombor/tuzatish", json={"mato_id": mid, "haqiqiy_qoldiq": "1"}, headers=h["bos"]), 422)

        print("--- O'chirish himoyasi ---")
        t("bos: harakati bor matoni o'chirish", await c.delete(f"/matolar/{mid}", headers=h["bos"]), 409)
        t("bos: o'rniga nofaol qilish", await c.put(f"/matolar/{mid}", json={"faol": False}, headers=h["bos"]), 200)
        t("nofaol matoga kirim", await c.post("/ombor/mato-kirim", json={"mato_id": mid, "miqdor": "1"}, headers=h["admin"]), 400)


async def test_mato_ombori():
    try:
        await main()
    finally:
        await tozala()
        await engine.dispose()
    xulosa()
