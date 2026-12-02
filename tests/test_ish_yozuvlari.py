"""Ish yozish moduli sinovi. Barcha sinov ma'lumotlari oxirida o'chiriladi."""
import asyncio
import uuid
from datetime import timedelta

import httpx
from sqlalchemy import delete, select, update

from app.database import SessionLocal, engine
from app.main import app
from app.models import (Bolim, BoshqaruvchiBolim, Foydalanuvchi, IshbayNarx, IshYozuvi, MahsulotTuri, Mijoz,
                        Model, Rang, Razmer, Sotuv)
from app.models.enums import Rol
from app.utils.deps import kirish_limiti
from app.utils.security import bugun, parol_hash

from tests.yordamchi import t, tekshir, xulosa

P = "sinov_parol_123"
TEL = {"bos": "+998000000021", "bsh": "+998000000022", "bsh2": "+998000000023",
       "tik1": "+998000000024", "tik2": "+998000000025", "sot": "+998000000026", "asosiy": "+998000000027"}


async def tozala():
    async with SessionLocal() as db:
        idlar = select(Foydalanuvchi.id).where(Foydalanuvchi.telefon.like("+998000000%"))
        await db.execute(delete(Sotuv).where(Sotuv.bergan_id.in_(idlar)))
        await db.execute(delete(IshYozuvi).where(IshYozuvi.yozgan_id.in_(idlar)))
        await db.execute(delete(IshbayNarx).where(IshbayNarx.model_id.in_(select(Model.id).where(Model.nomi.like("Sinov%")))))
        await db.execute(delete(Mijoz).where(Mijoz.nomi.like("Sinov%")))
        for j in (Model, MahsulotTuri, Rang, Razmer):
            await db.execute(delete(j).where(j.nomi.like("Sinov%")))
        await db.execute(delete(Foydalanuvchi).where(Foydalanuvchi.telefon.like("+998000000%")))
        await db.execute(delete(Bolim).where(Bolim.nomi.like("Sinov%")))
        await db.commit()


async def main():
    await tozala()
    async with SessionLocal() as db:
        tikuv, qadoq, boshqa = Bolim(nomi="Sinov Tikuv"), Bolim(nomi="Sinov Qadoqlash", yakuniy_bosqich=True), Bolim(nomi="Sinov Boshqa")
        m, tr, rg, rz = Model(nomi="Sinov Futbolka"), MahsulotTuri(nomi="Sinov Erkak"), Rang(nomi="Sinov Oq"), Razmer(nomi="Sinov L")
        db.add_all([tikuv, qadoq, boshqa, m, tr, rg, rz])
        await db.flush()
        sozlama = {"bos": (Rol.bos, None), "bsh": (Rol.boshqaruvchi, None), "bsh2": (Rol.boshqaruvchi, None),
                   "tik1": (Rol.tikuvchi, tikuv.id), "tik2": (Rol.tikuvchi, qadoq.id), "sot": (Rol.sotuvchi, None),
                   "asosiy": (Rol.admin, None)}
        u = {}
        for k, (rol, b) in sozlama.items():
            u[k] = Foydalanuvchi(fio=f"Sinov {k}", telefon=TEL[k], parol_hash=parol_hash(P), rol=rol, bolim_id=b)
            db.add(u[k])
        await db.flush()
        db.add_all([BoshqaruvchiBolim(boshqaruvchi_id=u["bsh"].id, bolim_id=tikuv.id),
                    BoshqaruvchiBolim(boshqaruvchi_id=u["bsh"].id, bolim_id=qadoq.id),
                    BoshqaruvchiBolim(boshqaruvchi_id=u["bsh2"].id, bolim_id=boshqa.id)])
        await db.commit()
        B = {"tikuv": tikuv.id, "qadoq": qadoq.id, "boshqa": boshqa.id}
        U = {k: v.id for k, v in u.items()}
        mahsulot = {"model_id": m.id, "tur_id": tr.id, "rang_id": rg.id, "razmer_id": rz.id}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        h = {}
        for k in TEL:
            kirish_limiti._urinishlar.clear()
            r = await c.post("/auth/kirish", json={"telefon": TEL[k], "parol": P})
            if k.startswith("tik"):
                t(f"{k}: tikuvchi ilovaga kira olmaydi", r, 401)
                continue
            h[k] = {"Authorization": f"Bearer {r.json()['access_token']}"}

        async def qoldiq():
            r = await c.get(f"/ombor/tayyor-mahsulot?model_id={mahsulot['model_id']}", headers=h["bos"])
            return sum(x["qoldiq"] for x in r.json())

        print("--- Ishbay narx (bos) ---")
        t("bos: Tikuv bo'limiga 3000 so'm", await c.post("/ishbay-narxlar", json={"model_id": mahsulot["model_id"], "tur_id": mahsulot["tur_id"], "bolim_id": B["tikuv"], "narx": "3000"}, headers=h["bos"]), 201)
        t("xuddi shu sanaga takror", await c.post("/ishbay-narxlar", json={"model_id": mahsulot["model_id"], "tur_id": mahsulot["tur_id"], "bolim_id": B["tikuv"], "narx": "3100"}, headers=h["bos"]), 409)
        t("boshqaruvchi: ishbay narxlarni ko'rish", await c.get("/ishbay-narxlar", headers=h["bsh"]), 403)

        print("--- Ish yozish (admin) ---")
        r = t("boshqaruvchi: Tikuvga 30 ta (tik1)", await c.post("/ish-yozuvlari", json={**mahsulot, "ishchi_id": U["tik1"], "bolim_id": B["tikuv"], "soni": 30, "izoh": "Yoqasi tikildi"}, headers=h["bsh"]), 201)
        y1 = r.json()
        tekshir("boshqaruvchi javobida narx YO'Q", "narx" not in y1 and "summa" not in y1)
        tekshir("yozgan_id = boshqaruvchi (server qo'ydi)", y1["yozgan_id"] == U["bsh"])
        r = await c.get(f"/ish-yozuvlari/{y1['id']}", headers=h["bos"])
        tekshir(f"bos ko'radi: narx {r.json().get('narx')}, summa {r.json().get('summa')}", float(r.json()["narx"]) == 3000 and float(r.json()["summa"]) == 90000)
        t("boshqaruvchi narx yuborsa", await c.post("/ish-yozuvlari", json={**mahsulot, "ishchi_id": U["tik1"], "bolim_id": B["tikuv"], "soni": 1, "narx": 99999}, headers=h["bsh"]), 422)
        t("boshqaruvchi yozgan_id yuborsa", await c.post("/ish-yozuvlari", json={**mahsulot, "ishchi_id": U["tik1"], "bolim_id": B["tikuv"], "soni": 1, "yozgan_id": U["bos"]}, headers=h["bsh"]), 422)
        t("boshqaruvchi: begona bo'limga", await c.post("/ish-yozuvlari", json={**mahsulot, "ishchi_id": U["tik1"], "bolim_id": B["boshqa"], "soni": 1}, headers=h["bsh"]), 403)
        kecha = (bugun() - timedelta(days=1)).isoformat()
        t("boshqaruvchi: kechagi sanaga", await c.post("/ish-yozuvlari", json={**mahsulot, "ishchi_id": U["tik1"], "bolim_id": B["tikuv"], "soni": 1, "sana": kecha}, headers=h["bsh"]), 403)
        t("bos: ertangi sanaga", await c.post("/ish-yozuvlari", json={**mahsulot, "ishchi_id": U["tik1"], "bolim_id": B["tikuv"], "soni": 1, "sana": (bugun() + timedelta(days=1)).isoformat()}, headers=h["bos"]), 400)
        t("ishchi o'rniga sotuvchi", await c.post("/ish-yozuvlari", json={**mahsulot, "ishchi_id": U["sot"], "bolim_id": B["tikuv"], "soni": 1}, headers=h["bsh"]), 400)
        t("sotuvchi: ish yozuvlari", await c.get("/ish-yozuvlari", headers=h["sot"]), 403)

        print("--- Yakuniy bo'lim → ombor, narxsiz yozuv ---")
        iu = str(uuid.uuid4())
        r = t("boshqaruvchi: Qadoqlashga 60 ta (narx hali yo'q)", await c.post("/ish-yozuvlari", json={**mahsulot, "uuid": iu, "ishchi_id": U["tik2"], "bolim_id": B["qadoq"], "soni": 60}, headers=h["bsh"]), 201)
        y2 = r.json()
        r = t("xuddi shu uuid qayta (offline takror)", await c.post("/ish-yozuvlari", json={**mahsulot, "uuid": iu, "ishchi_id": U["tik2"], "bolim_id": B["qadoq"], "soni": 60}, headers=h["bsh"]), 201)
        tekshir("ikkinchi marta yozilmadi", r.json()["id"] == y2["id"])
        tekshir(f"omborda 60 ta (Tikuvdagi 30 ta hisoblanmadi): {await qoldiq()}", await qoldiq() == 60)
        r = await c.get(f"/ish-yozuvlari/{y2['id']}", headers=h["bos"])
        tekshir("narx belgilanmagan → 0", float(r.json()["narx"]) == 0)
        r = t("bos: Qadoqlashga 1000 so'm", await c.post("/ishbay-narxlar", json={"model_id": mahsulot["model_id"], "tur_id": mahsulot["tur_id"], "bolim_id": B["qadoq"], "narx": "1000"}, headers=h["bos"]), 201)
        tekshir(f"narxsiz yozuvga avtomatik qo'llandi: {r.json()['yangilangan_yozuvlar']} ta", r.json()["yangilangan_yozuvlar"] == 1)
        r = await c.get(f"/ish-yozuvlari/{y2['id']}", headers=h["bos"])
        tekshir(f"endi narx 1000, summa {r.json()['summa']}", float(r.json()["summa"]) == 60000)

        print("--- Sotuvdan keyin kirimni kamaytirish ---")
        t("sotuvchi: 50 ta sotdi", await c.post("/sotuvlar", json={**mahsulot, "soni": 50}, headers=h["sot"]), 201)
        t("boshqaruvchi: sotilgan yozuvni o'chirish", await c.delete(f"/ish-yozuvlari/{y2['id']}", headers=h["bsh"]), 400)
        t("boshqaruvchi: 60 → 55 (5 ta kamayadi, 10 ta bor)", await c.put(f"/ish-yozuvlari/{y2['id']}", json={"soni": 55}, headers=h["bsh"]), 200)
        t("boshqaruvchi: 55 → 40 (15 ta kamayadi, 5 ta bor)", await c.put(f"/ish-yozuvlari/{y2['id']}", json={"soni": 40}, headers=h["bsh"]), 400)
        tekshir(f"ombor manfiy emas: {await qoldiq()}", await qoldiq() == 5)

        print("--- Kim nimani ko'radi ---")
        r = t("boshqaruvchi2 (boshqa bo'lim): ro'yxat", await c.get("/ish-yozuvlari", headers=h["bsh2"]), 200)
        tekshir("boshqaruvchi2 begona bo'lim yozuvlarini ko'rmaydi", r.json() == [])
        t("boshqaruvchi2: begona yozuv", await c.get(f"/ish-yozuvlari/{y1['id']}", headers=h["bsh2"]), 404)

        print("--- Admin bosh sahifasi va bo'lim ichi ---")
        r = t("bugun yozganlarim", await c.get("/ish-yozuvlari/bugun-yozganlarim", headers=h["bsh"]), 200)
        tekshir(f"'{r.json()['yozuvlar_soni']} ёзув · {r.json()['jami_dona']} дона'", r.json()["yozuvlar_soni"] == 2 and r.json()["jami_dona"] == 85)
        r = t("Tikuv bo'limi bugun", await c.get(f"/bolimlar/{B['tikuv']}/bugun", headers=h["bsh"]), 200)
        tekshir(f"'{r.json()['nomi']}: {r.json()['jami_dona']} дона · {r.json()['ishchilar_soni']} та ишчи'", r.json()["jami_dona"] == 30 and r.json()["ishchilar_soni"] == 1)
        t("boshqaruvchi2: Tikuv bo'limi", await c.get(f"/bolimlar/{B['tikuv']}/bugun", headers=h["bsh2"]), 403)

        print("--- Tahrirlash qoidalari ---")
        r = t("bos: Tikuvga 5 ta yozdi", await c.post("/ish-yozuvlari", json={**mahsulot, "ishchi_id": U["tik1"], "bolim_id": B["tikuv"], "soni": 5}, headers=h["bos"]), 201)
        t("boshqaruvchi: bos yozganini o'zgartirish", await c.put(f"/ish-yozuvlari/{r.json()['id']}", json={"soni": 6}, headers=h["bsh"]), 403)
        async with SessionLocal() as db:
            await db.execute(update(IshYozuvi).where(IshYozuvi.id == y1["id"]).values(sana=bugun() - timedelta(days=1)))
            await db.commit()
        t("boshqaruvchi: kechagi yozuvni o'zgartirish", await c.put(f"/ish-yozuvlari/{y1['id']}", json={"soni": 31}, headers=h["bsh"]), 403)
        t("boshqaruvchi: kechagi yozuvni o'chirish", await c.delete(f"/ish-yozuvlari/{y1['id']}", headers=h["bsh"]), 403)
        t("bos: kechagini tuzatish", await c.put(f"/ish-yozuvlari/{y1['id']}", json={"soni": 35}, headers=h["bos"]), 200)
        t("bos: Tikuvdagi (yakuniy emas) yozuvni o'chirish", await c.delete(f"/ish-yozuvlari/{y1['id']}", headers=h["bos"]), 204)

        print("--- Asosiy boshqaruvchi (admin): kuzatadi, tuzatadi, pulni ko'radi ---")
        ha = h["asosiy"]
        r = t("admin: hamma yozuvlar", await c.get("/ish-yozuvlari", headers=ha), 200)
        tekshir(f"admin hamma bo'limni ko'radi, narx bilan: {len(r.json())} ta", len(r.json()) >= 2 and all("narx" in x and "summa" in x for x in r.json()))
        r = t("admin: faqat boshqaruvchi yozganlari (yozgan_id)", await c.get(f"/ish-yozuvlari?yozgan_id={U['bsh']}", headers=ha), 200)
        tekshir("filtr ishlaydi", r.json() and all(x["yozgan_id"] == U["bsh"] for x in r.json()))
        r = t("admin: kim qancha yozdi (bugun)", await c.get("/ish-yozuvlari/yozuvchilar", headers=ha), 200)
        k = {x["yozgan_id"]: x for x in r.json()}
        tekshir(f"boshqaruvchi: {k.get(U['bsh'], {}).get('jami_dona')} dona, summa {k.get(U['bsh'], {}).get('jami_summa')}",
                k.get(U["bsh"], {}).get("jami_dona") == 55 and float(k[U["bsh"]]["jami_summa"]) == 55000)
        tekshir("hech narsa yozmagan boshqaruvchi2 ham 0 bilan chiqadi", k.get(U["bsh2"], {}).get("jami_dona") == 0)
        t("boshqaruvchi: kim qancha yozdi (ruxsat yo'q)", await c.get("/ish-yozuvlari/yozuvchilar", headers=h["bsh"]), 403)
        t("admin: ishbay narxlarni ko'radi", await c.get("/ishbay-narxlar", headers=ha), 200)
        t("admin: ishbay narx qo'ya olmaydi", await c.post("/ishbay-narxlar", json={"model_id": mahsulot["model_id"], "tur_id": mahsulot["tur_id"], "bolim_id": B["boshqa"], "narx": "1"}, headers=ha), 403)
        r = t("admin: istalgan bo'limga, kechagi sana bilan yozadi", await c.post("/ish-yozuvlari", json={**mahsulot, "ishchi_id": U["tik1"], "bolim_id": B["boshqa"], "soni": 2, "sana": kecha}, headers=ha), 201)
        tekshir("admin javobida narx bor", "narx" in r.json())
        async with SessionLocal() as db:
            await db.execute(update(IshYozuvi).where(IshYozuvi.id == y2["id"]).values(sana=bugun() - timedelta(days=2)))
            await db.commit()
        t("boshqaruvchi: o'z eski yozuvini tuzata olmaydi", await c.put(f"/ish-yozuvlari/{y2['id']}", json={"soni": 56}, headers=h["bsh"]), 403)
        r = t("admin: boshqaruvchining eski yozuvini tuzatadi", await c.put(f"/ish-yozuvlari/{y2['id']}", json={"soni": 56}, headers=ha), 200)
        tekshir("tuzatildi, yozgan_id o'zgarmadi", r.json()["soni"] == 56 and r.json()["yozgan_id"] == U["bsh"])
        r = t("admin: ishlab chiqarish hisoboti", await c.get("/hisobotlar/ishlab-chiqarish", headers=ha), 200)
        tekshir("admin hisobotida summa bor", r.json().get("jami_summa") is not None)
        r = t("boshqaruvchi: ishlab chiqarish hisoboti", await c.get("/hisobotlar/ishlab-chiqarish", headers=h["bsh"]), 200)
        tekshir("boshqaruvchi hisobotida summa yo'q", "jami_summa" not in r.json())
        t("admin: oylik (ruxsat yo'q)", await c.get("/oylik/davrlar", headers=ha), 403)
        t("admin: sotuv hisoboti (ruxsat yo'q)", await c.get("/hisobotlar/sotuv", headers=ha), 403)
        t("admin: xodim qo'sha olmaydi", await c.post("/foydalanuvchilar", json={"fio": "Sinov X", "rol": "tikuvchi", "bolim_id": B["tikuv"]}, headers=ha), 403)

        print("--- Narx o'zgarishi ---")
        ertaga = (bugun() + timedelta(days=1)).isoformat()
        t("bos: ertadan Tikuv 3500", await c.post("/ishbay-narxlar", json={"model_id": mahsulot["model_id"], "tur_id": mahsulot["tur_id"], "bolim_id": B["tikuv"], "narx": "3500", "amal_boshi": ertaga}, headers=h["bos"]), 201)
        r = await c.get(f"/ishbay-narxlar?bolim_id={B['tikuv']}&faqat_amaldagi=false", headers=h["bos"])
        tarix = sorted((x["amal_boshi"], x["amal_oxiri"], x["narx"]) for x in r.json())
        tekshir(f"eski narx bugun yopildi, yangisi ertadan: {tarix}", len(tarix) == 2 and tarix[0][1] == bugun().isoformat() and tarix[1][1] is None)


async def test_ish_yozuvlari():
    try:
        await main()
    finally:
        await tozala()
        await engine.dispose()
    xulosa()
