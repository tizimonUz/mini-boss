"""Oylik moduli sinovi (2020-yil yanvar davri). Barcha sinov ma'lumotlari oxirida o'chiriladi."""
import asyncio
from datetime import date

import httpx
from sqlalchemy import delete, select

from app.database import SessionLocal, engine
from app.main import app
from app.models import (Bolim, Foydalanuvchi, IshbayNarx, IshYozuvi, MahsulotTuri, Model, OylikDavri,
                        OylikHisobi, OylikTolovi)
from app.models.enums import Rol
from app.utils.deps import kirish_limiti
from app.utils.security import parol_hash

from tests.yordamchi import t, tekshir, xulosa

P = "sinov_parol_123"
TEL = {"bos": "+998000000031", "admin": "+998000000032", "sot": "+998000000033",
       "tik1": "+998000000034", "tik2": "+998000000035", "sot2": "+998000000036"}


async def tozala():
    async with SessionLocal() as db:
        davrlar = select(OylikDavri.id).where(OylikDavri.boshlanish < date(2021, 1, 1))
        await db.execute(delete(OylikTolovi).where(OylikTolovi.davr_id.in_(davrlar)))
        await db.execute(delete(OylikHisobi).where(OylikHisobi.davr_id.in_(davrlar)))
        await db.execute(delete(OylikDavri).where(OylikDavri.boshlanish < date(2021, 1, 1)))
        idlar = select(Foydalanuvchi.id).where(Foydalanuvchi.telefon.like("+998000000%"))
        await db.execute(delete(IshYozuvi).where(IshYozuvi.yozgan_id.in_(idlar)))
        await db.execute(delete(IshbayNarx).where(IshbayNarx.model_id.in_(select(Model.id).where(Model.nomi.like("Sinov%")))))
        for j in (Model, MahsulotTuri):
            await db.execute(delete(j).where(j.nomi.like("Sinov%")))
        await db.execute(delete(Foydalanuvchi).where(Foydalanuvchi.telefon.like("+998000000%")))
        await db.execute(delete(Bolim).where(Bolim.nomi.like("Sinov%")))
        await db.commit()


def qator(hisobot, ishchi_id):
    return next(q for q in hisobot["qatorlar"] if q["ishchi_id"] == ishchi_id)


async def main():
    await tozala()
    async with SessionLocal() as db:
        tikuv, dazmol = Bolim(nomi="Sinov Tikuv"), Bolim(nomi="Sinov Dazmol")
        m, tr = Model(nomi="Sinov Futbolka"), MahsulotTuri(nomi="Sinov Erkak")
        db.add_all([tikuv, dazmol, m, tr])
        await db.flush()
        u = {}
        for k, rol in {"bos": Rol.bos, "admin": Rol.boshqaruvchi, "sot": Rol.sotuvchi, "tik1": Rol.tikuvchi, "tik2": Rol.tikuvchi, "sot2": Rol.sotuvchi}.items():
            u[k] = Foydalanuvchi(fio=f"Sinov {k}", telefon=TEL[k], parol_hash=parol_hash(P), rol=rol,
                                 bolim_id=tikuv.id if rol == Rol.tikuvchi else None)
            db.add(u[k])
        await db.commit()
        U = {k: v.id for k, v in u.items()}
        B = {"tikuv": tikuv.id, "dazmol": dazmol.id}
        mah = {"model_id": m.id, "tur_id": tr.id}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        h = {}
        for k in TEL:
            if k.startswith("tik"):
                continue  # tikuvchi ilovaga kirmaydi
            kirish_limiti._urinishlar.clear()
            r = await c.post("/auth/kirish", json={"telefon": TEL[k], "parol": P})
            h[k] = {"Authorization": f"Bearer {r.json()['access_token']}"}

        print("--- Tayyorgarlik: narx va ish yozuvlari (2020-yil yanvar) ---")
        t("ishbay narx: Tikuv 2000", await c.post("/ishbay-narxlar", json={**mah, "bolim_id": B["tikuv"], "narx": "2000", "amal_boshi": "2020-01-01"}, headers=h["bos"]), 201)
        yozuvlar = [("tik1", "tikuv", "2020-01-05", 30), ("tik1", "tikuv", "2020-01-10", 20),
                    ("tik2", "tikuv", "2020-01-06", 10), ("tik2", "dazmol", "2020-01-07", 5)]
        yid = []
        for kim, bolim, sana, soni in yozuvlar:
            r = t(f"{kim}: {sana} {bolim} {soni} ta", await c.post("/ish-yozuvlari", json={**mah, "ishchi_id": U[kim], "bolim_id": B[bolim], "soni": soni, "sana": sana}, headers=h["bos"]), 201)
            yid.append(r.json()["id"])

        print("--- Sotuvchiga belgilangan oylik ---")
        r = t("bos: sotuvchiga 3 000 000 belgilash", await c.put(f"/foydalanuvchilar/{U['sot']}", json={"belgilangan_oylik": "3000000"}, headers=h["bos"]), 200)
        tekshir("profilda ko'rinadi", float(r.json()["belgilangan_oylik"]) == 3000000)
        t("tikuvchiga belgilangan oylik (ruxsat yo'q)", await c.put(f"/foydalanuvchilar/{U['tik1']}", json={"belgilangan_oylik": "100"}, headers=h["bos"]), 400)
        t("yangi tikuvchini belgilangan oylik bilan qo'shish", await c.post("/foydalanuvchilar", json={"fio": "Sinov X", "telefon": "+998000000039", "parol": P, "rol": "tikuvchi", "bolim_id": B["tikuv"], "belgilangan_oylik": "100"}, headers=h["bos"]), 422)
        r = t("sotuvchi o'z profilida summani ko'radi", await c.get("/auth/men", headers=h["sot"]), 200)
        tekshir("…3 000 000", float(r.json()["belgilangan_oylik"]) == 3000000)

        print("--- Davr ---")
        r = t("bos: 1–15 yanvar davri", await c.post("/oylik/davrlar", json={"boshlanish": "2020-01-01", "tugash": "2020-01-15"}, headers=h["bos"]), 201)
        did = r.json()["id"]
        t("ustma-ust davr (10–20 yanvar)", await c.post("/oylik/davrlar", json={"boshlanish": "2020-01-10", "tugash": "2020-01-20"}, headers=h["bos"]), 409)
        t("teskari sanalar", await c.post("/oylik/davrlar", json={"boshlanish": "2020-02-10", "tugash": "2020-02-01"}, headers=h["bos"]), 422)
        t("admin: oylik davrlar", await c.get("/oylik/davrlar", headers=h["admin"]), 403)
        r = t("sotuvchi: oylik davrlar (faqat sanalar)", await c.get("/oylik/davrlar", headers=h["sot"]), 200)
        tekshir("sotuvchiga yopgan_id ko'rinmaydi", all("yopgan_id" not in d for d in r.json()))

        print("--- Hisoblash ---")
        r = t("bos: davr hisoboti", await c.get(f"/oylik/davrlar/{did}", headers=h["bos"]), 200)
        hb = r.json()
        q1, q2 = qator(hb, U["tik1"]), qator(hb, U["tik2"])
        tekshir(f"tik1: 50 dona × 2000 = {q1['hisoblangan']}", q1["jami_soni"] == 50 and float(q1["hisoblangan"]) == 100000)
        tekshir(f"tik2: 15 dona, 10×2000 + 5×0 = {q2['hisoblangan']}", q2["jami_soni"] == 15 and float(q2["hisoblangan"]) == 20000)
        qs = qator(hb, U["sot"])
        tekshir(f"sotuvchi davrga o'zi tushdi: {qs['hisob_turi']}, {qs['hisoblangan']}", qs["hisob_turi"] == "belgilangan" and float(qs["hisoblangan"]) == 3000000)
        tekshir("belgilangan oyligi yo'q sot2 avtomatik tushmadi", all(q["ishchi_id"] != U["sot2"] for q in hb["qatorlar"]))
        tekshir(f"Жами тўланади: 100000 + 20000 + 3000000 = {hb['jami_tolanadi']}", float(hb["jami_tolanadi"]) == 3120000)
        tekshir(f"narxsiz yozuvlar: {hb['narxsiz_yozuvlar']}", hb["narxsiz_yozuvlar"] == 1)
        r = t("sotuvchi: davr hisoboti", await c.get(f"/oylik/davrlar/{did}", headers=h["sot"]), 200)
        tekshir("sotuvchi faqat o'z qatorini ko'radi", [q["ishchi_id"] for q in r.json()["qatorlar"]] == [U["sot"]])

        print("--- Sotuvchi summasini o'zgartirish ---")
        r = t("bos: sotuvchi bu davrda 1 500 000 (yarim oy ishladi)", await c.put(f"/oylik/hisoblar/{qs['hisob_id']}", json={"hisoblangan": "1500000", "izoh": "Yarim oy"}, headers=h["bos"]), 200)
        tekshir("o'zgardi", float(qator(r.json(), U["sot"])["hisoblangan"]) == 1500000)
        r = await c.get(f"/oylik/davrlar/{did}", headers=h["bos"])
        tekshir("qayta hisoblashda bos kiritgan summa saqlanib qoldi", float(qator(r.json(), U["sot"])["hisoblangan"]) == 1500000)
        t("tikuvchining hisoblanganini qo'lda o'zgartirish", await c.put(f"/oylik/hisoblar/{q1['hisob_id']}", json={"hisoblangan": "999999"}, headers=h["bos"]), 400)
        r = t("bos: sot2 ni davrga qo'lda qo'shish (800 000)", await c.post(f"/oylik/davrlar/{did}/xodimlar", json={"ishchi_id": U["sot2"], "hisoblangan": "800000"}, headers=h["bos"]), 201)
        tekshir("sot2 jadvalda", float(qator(r.json(), U["sot2"])["hisoblangan"]) == 800000)
        t("sot2 ni takror qo'shish", await c.post(f"/oylik/davrlar/{did}/xodimlar", json={"ishchi_id": U["sot2"], "hisoblangan": "1"}, headers=h["bos"]), 409)
        t("tikuvchini qo'lda qo'shish", await c.post(f"/oylik/davrlar/{did}/xodimlar", json={"ishchi_id": U["tik1"], "hisoblangan": "1"}, headers=h["bos"]), 400)
        t("sotuvchi: o'zini qo'shish", await c.post(f"/oylik/davrlar/{did}/xodimlar", json={"ishchi_id": U["sot"], "hisoblangan": "9999999"}, headers=h["sot"]), 403)
        t("sotuvchi: o'z summasini oshirish", await c.put(f"/oylik/hisoblar/{qs['hisob_id']}", json={"hisoblangan": "9999999"}, headers=h["sot"]), 403)
        t("bos: sotuvchiga avans 500 000", await c.post("/oylik/tolovlar", json={"davr_id": did, "ishchi_id": U["sot"], "summa": "500000", "tolov_turi": "avans"}, headers=h["bos"]), 201)
        r = t("sotuvchi: /men/oylik", await c.get("/men/oylik", headers=h["sot"]), 200)
        ms = next(x for x in r.json() if x["davr_id"] == did)
        tekshir(f"sotuvchi: hisoblangan {ms['jami_summa']}, olgan {ms['tolangan']}, qoldiq {ms['qoldiq']}", float(ms["qoldiq"]) == 1000000)
        r = t("sotuvchi: to'lovlarim", await c.get("/oylik/tolovlar", headers=h["sot"]), 200)
        tekshir("sotuvchi faqat o'z to'lovini ko'radi", len(r.json()) == 1 and r.json()[0]["ishchi_id"] == U["sot"])

        print("--- Bonus, jarima, to'lov ---")
        r = t("bos: tik1 ga bonus 10000, jarima 5000", await c.put(f"/oylik/hisoblar/{q1['hisob_id']}", json={"bonus": "10000", "jarima": "5000", "izoh": "Sifatli ish"}, headers=h["bos"]), 200)
        tekshir(f"tik1 jami: 100000 + 10000 − 5000 = {qator(r.json(), U['tik1'])['jami_summa']}", float(qator(r.json(), U["tik1"])["jami_summa"]) == 105000)
        t("manfiy bonus", await c.put(f"/oylik/hisoblar/{q1['hisob_id']}", json={"bonus": "-1"}, headers=h["bos"]), 422)
        r = t("bos: tik1 ga avans 50000", await c.post("/oylik/tolovlar", json={"davr_id": did, "ishchi_id": U["tik1"], "summa": "50000", "tolov_turi": "avans"}, headers=h["bos"]), 201)
        tid = r.json()["id"]
        tekshir("tolagan_id = bos (server qo'ydi)", r.json()["tolagan_id"] == U["bos"])
        t("adminga oylik to'lash (tizimda oyligi yo'q)", await c.post("/oylik/tolovlar", json={"davr_id": did, "ishchi_id": U["admin"], "summa": "1000", "tolov_turi": "avans"}, headers=h["bos"]), 400)
        t("0 so'm to'lov", await c.post("/oylik/tolovlar", json={"davr_id": did, "ishchi_id": U["tik1"], "summa": "0", "tolov_turi": "avans"}, headers=h["bos"]), 422)
        t("boshqaruvchi: tikuvchiga to'lov yozish", await c.post("/oylik/tolovlar", json={"davr_id": did, "ishchi_id": U["tik1"], "summa": "999999", "tolov_turi": "oylik"}, headers=h["admin"]), 403)
        t("sotuvchi: bonus qo'yish", await c.put(f"/oylik/hisoblar/{q1['hisob_id']}", json={"bonus": "999999"}, headers=h["sot"]), 403)
        r = t("bos: tik1 to'lovlari", await c.get(f"/oylik/tolovlar?ishchi_id={U['tik1']}", headers=h["bos"]), 200)
        tekshir("tik1 ga bitta to'lov (50000)", len(r.json()) == 1 and float(r.json()[0]["summa"]) == 50000)
        r = t("sotuvchi: tikuvchining to'lovini ko'rmaydi", await c.get("/oylik/tolovlar", headers=h["sot"]), 200)
        tekshir("sotuvchida tik1 to'lovi yo'q", all(x["ishchi_id"] != U["tik1"] for x in r.json()))

        print("--- Davrni yopish ---")
        t("yopish (narxsiz yozuv bor)", await c.put(f"/oylik/davrlar/{did}/yopish", headers=h["bos"]), 400)
        t("sotuvchi: davrni yopish", await c.put(f"/oylik/davrlar/{did}/yopish?majburan=true", headers=h["sot"]), 403)
        t("bos: majburan yopish", await c.put(f"/oylik/davrlar/{did}/yopish?majburan=true", headers=h["bos"]), 200)
        t("qayta yopish", await c.put(f"/oylik/davrlar/{did}/yopish", headers=h["bos"]), 400)
        t("yopiq davrda: bos ish yozuvini o'zgartirish", await c.put(f"/ish-yozuvlari/{yid[0]}", json={"soni": 31}, headers=h["bos"]), 400)
        t("yopiq davrda: bos ish yozuvini o'chirish", await c.delete(f"/ish-yozuvlari/{yid[0]}", headers=h["bos"]), 400)
        t("yopiq davrga yangi ish yozish", await c.post("/ish-yozuvlari", json={**mah, "ishchi_id": U["tik1"], "bolim_id": B["tikuv"], "soni": 1, "sana": "2020-01-08"}, headers=h["bos"]), 400)
        t("yopiq davrda bonus", await c.put(f"/oylik/hisoblar/{q1['hisob_id']}", json={"bonus": "1"}, headers=h["bos"]), 400)
        r = t("Dazmolga narx (yopiq davrdagi 0 so'mli yozuv)", await c.post("/ishbay-narxlar", json={**mah, "bolim_id": B["dazmol"], "narx": "500", "amal_boshi": "2020-01-01"}, headers=h["bos"]), 201)
        tekshir("yopiq davrdagi yozuvga narx qo'llanmadi", r.json()["yangilangan_yozuvlar"] == 0)
        r = await c.get(f"/oylik/davrlar/{did}", headers=h["bos"])
        tekshir("yopiq davr hisobi o'zgarmadi (tik2 hamon 20000)", float(qator(r.json(), U["tik2"])["hisoblangan"]) == 20000)
        t("yopiq davrga to'lov (ruxsat)", await c.post("/oylik/tolovlar", json={"davr_id": did, "ishchi_id": U["tik1"], "summa": "55000", "tolov_turi": "oylik", "usul": "karta"}, headers=h["bos"]), 201)
        r = await c.get(f"/oylik/davrlar/{did}", headers=h["bos"])
        tekshir(f"tik1 qoldiq 0: {qator(r.json(), U['tik1'])['qoldiq']}", float(qator(r.json(), U["tik1"])["qoldiq"]) == 0)

        print("--- Qayta ochish ---")
        t("bos: davrni qayta ochish", await c.put(f"/oylik/davrlar/{did}/ochish", headers=h["bos"]), 200)
        t("endi ish yozuvini tuzatsa bo'ladi (30 → 40)", await c.put(f"/ish-yozuvlari/{yid[0]}", json={"soni": 40}, headers=h["bos"]), 200)
        r = await c.get(f"/oylik/davrlar/{did}", headers=h["bos"])
        tekshir(f"qayta hisoblandi: tik1 60 dona, {qator(r.json(), U['tik1'])['hisoblangan']}", float(qator(r.json(), U["tik1"])["hisoblangan"]) == 120000)
        t("xato to'lovni o'chirish", await c.delete(f"/oylik/tolovlar/{tid}", headers=h["bos"]), 204)


async def test_oylik():
    try:
        await main()
    finally:
        await tozala()
        await engine.dispose()
    xulosa()
