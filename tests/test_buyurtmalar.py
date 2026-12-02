"""Buyurtmalar moduli sinovi. Barcha sinov ma'lumotlari oxirida o'chiriladi."""
import asyncio
from datetime import timedelta

import httpx
from sqlalchemy import delete, select

from app.database import SessionLocal, engine
from app.main import app
from app.models import (Bolim, BoshqaruvchiBolim, Buyurtma, Foydalanuvchi, IshYozuvi, MahsulotTuri, Mato,
                        MatoHarakati, Mijoz, Model, Rang, Razmer, Sotuv)
from app.models.enums import Rol
from app.utils.deps import kirish_limiti
from app.utils.security import bugun, parol_hash

from tests.yordamchi import t, tekshir, xulosa

P = "sinov_parol_123"
TEL = {"bos": "+998000000051", "admin": "+998000000052", "sot": "+998000000053", "tik": "+998000000054"}


async def tozala():
    async with SessionLocal() as db:
        idlar = select(Foydalanuvchi.id).where(Foydalanuvchi.telefon.like("+998000000%"))
        await db.execute(delete(Sotuv).where(Sotuv.bergan_id.in_(idlar)))
        await db.execute(delete(IshYozuvi).where(IshYozuvi.yozgan_id.in_(idlar)))
        await db.execute(delete(MatoHarakati).where(MatoHarakati.yaratgan_id.in_(idlar)))
        await db.execute(delete(Buyurtma).where(Buyurtma.model_id.in_(select(Model.id).where(Model.nomi.like("Sinov%")))))
        await db.execute(delete(Mato).where(Mato.nomi.like("Sinov%")))
        await db.execute(delete(Mijoz).where(Mijoz.nomi.like("Sinov%")))
        for j in (Model, MahsulotTuri, Rang, Razmer):
            await db.execute(delete(j).where(j.nomi.like("Sinov%")))
        await db.execute(delete(Foydalanuvchi).where(Foydalanuvchi.telefon.like("+998000000%")))
        await db.execute(delete(Bolim).where(Bolim.nomi.like("Sinov%")))
        await db.commit()


async def main():
    await tozala()
    async with SessionLocal() as db:
        tikuv, qadoq = Bolim(nomi="Sinov Tikuv"), Bolim(nomi="Sinov Qadoqlash", yakuniy_bosqich=True)
        ma, mb = Model(nomi="Sinov Futbolka"), Model(nomi="Sinov Xudi")
        tur, rang = MahsulotTuri(nomi="Sinov Erkak"), Rang(nomi="Sinov Qora")
        xl, l_ = Razmer(nomi="Sinov XL"), Razmer(nomi="Sinov L")
        m1, m2 = Mijoz(nomi="Sinov Do'kon 1"), Mijoz(nomi="Sinov Do'kon 2")
        mato = Mato(nomi="Sinov Kulirka")
        db.add_all([tikuv, qadoq, ma, mb, tur, rang, xl, l_, m1, m2, mato])
        await db.flush()
        u = {}
        for k, rol in {"bos": Rol.bos, "admin": Rol.boshqaruvchi, "sot": Rol.sotuvchi, "tik": Rol.tikuvchi}.items():
            u[k] = Foydalanuvchi(fio=f"Sinov {k}", telefon=TEL[k], parol_hash=parol_hash(P), rol=rol,
                                 bolim_id=qadoq.id if rol == Rol.tikuvchi else None)
            db.add(u[k])
        await db.flush()
        db.add_all([BoshqaruvchiBolim(boshqaruvchi_id=u["admin"].id, bolim_id=b) for b in (tikuv.id, qadoq.id)])
        await db.commit()
        I = dict(tikuv=tikuv.id, qadoq=qadoq.id, ma=ma.id, mb=mb.id, tur=tur.id, rang=rang.id, xl=xl.id, l=l_.id,
                 m1=m1.id, m2=m2.id, mato=mato.id, tik=u["tik"].id)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        h = {}
        for k in TEL:
            if k.startswith("tik"):
                continue  # tikuvchi ilovaga kirmaydi
            kirish_limiti._urinishlar.clear()
            r = await c.post("/auth/kirish", json={"telefon": TEL[k], "parol": P})
            h[k] = {"Authorization": f"Bearer {r.json()['access_token']}"}

        tarkib = [{"tur_id": I["tur"], "rang_id": I["rang"], "razmer_id": I["xl"], "soni": 200},
                  {"tur_id": I["tur"], "rang_id": I["rang"], "razmer_id": I["l"], "soni": 100}]
        muddat = (bugun() + timedelta(days=10)).isoformat()

        print("--- Buyurtma yaratish ---")
        r = t("bos: 300 ta (XL 200 + L 100), mijoz 1", await c.post("/buyurtmalar", json={"model_id": I["ma"], "mijoz_id": I["m1"], "muddat": muddat, "tarkib": tarkib}, headers=h["bos"]), 201)
        b = r.json()
        tekshir(f"reja = tarkib yig'indisi: {b['reja_soni']}, holat {b['holat']}, foiz {b['foiz']}", b["reja_soni"] == 300 and b["holat"] == "yangi" and b["foiz"] == 0)
        t("reja_soni tarkibga mos emas", await c.post("/buyurtmalar", json={"model_id": I["ma"], "reja_soni": 999, "tarkib": tarkib}, headers=h["bos"]), 422)
        t("na reja, na tarkib", await c.post("/buyurtmalar", json={"model_id": I["ma"]}, headers=h["bos"]), 422)
        t("tarkibda takror qator", await c.post("/buyurtmalar", json={"model_id": I["ma"], "tarkib": [tarkib[0], tarkib[0]]}, headers=h["bos"]), 422)
        t("admin: buyurtma yaratish", await c.post("/buyurtmalar", json={"model_id": I["ma"], "reja_soni": 1}, headers=h["admin"]), 403)
        t("sotuvchi: buyurtmalar ro'yxati", await c.get("/buyurtmalar", headers=h["sot"]), 200)

        print("--- Ish yozuvlari → bajarilish ---")
        ish = {"ishchi_id": I["tik"], "model_id": I["ma"], "tur_id": I["tur"], "rang_id": I["rang"], "buyurtma_id": b["id"]}
        t("admin: Tikuvga 50 ta XL (buyurtma bilan)", await c.post("/ish-yozuvlari", json={**ish, "bolim_id": I["tikuv"], "razmer_id": I["xl"], "soni": 50}, headers=h["admin"]), 201)
        r = await c.get(f"/buyurtmalar/{b['id']}", headers=h["bos"])
        tekshir(f"holat avtomatik 'jarayonda', foiz hali 0 (yakuniy emas): {r.json()['holat']}, {r.json()['foiz']}", r.json()["holat"] == "jarayonda" and r.json()["tayyor"] == 0)
        t("boshqa model bilan buyurtmaga yozish", await c.post("/ish-yozuvlari", json={**ish, "model_id": I["mb"], "bolim_id": I["tikuv"], "razmer_id": I["xl"], "soni": 1}, headers=h["admin"]), 400)
        t("yo'q buyurtma", await c.post("/ish-yozuvlari", json={**ish, "buyurtma_id": 999999, "bolim_id": I["tikuv"], "razmer_id": I["xl"], "soni": 1}, headers=h["admin"]), 400)
        t("admin: Qadoqlashga 120 ta XL", await c.post("/ish-yozuvlari", json={**ish, "bolim_id": I["qadoq"], "razmer_id": I["xl"], "soni": 120}, headers=h["admin"]), 201)
        r = t("sotuvchi: buyurtma holati", await c.get(f"/buyurtmalar/{b['id']}", headers=h["sot"]), 200)
        bb = r.json()
        tekshir(f"Заказ {bb['tayyor']}/{bb['reja_soni']}, {bb['foiz']}%", bb["tayyor"] == 120 and bb["foiz"] == 40.0)
        xl_q = next(q for q in bb["tarkib"] if q["razmer_id"] == I["xl"])
        l_q = next(q for q in bb["tarkib"] if q["razmer_id"] == I["l"])
        tekshir(f"XL: {xl_q['tayyor']}/{xl_q['reja']} ({xl_q['foiz']}%), L: {l_q['tayyor']}/{l_q['reja']}", xl_q["foiz"] == 60.0 and l_q["tayyor"] == 0)

        print("--- Sotuv va mato bog'lanishi ---")
        sot = {"model_id": I["ma"], "tur_id": I["tur"], "rang_id": I["rang"], "razmer_id": I["xl"], "buyurtma_id": b["id"]}
        r = t("sotuvchi: buyurtmadan 100 ta (mijozsiz)", await c.post("/sotuvlar", json={**sot, "soni": 100}, headers=h["sot"]), 201)
        tekshir("mijoz buyurtmadan avtomatik qo'yildi", r.json()["mijoz_id"] == I["m1"] and r.json()["buyurtma_id"] == b["id"])
        t("boshqa mijozga berish", await c.post("/sotuvlar", json={**sot, "soni": 1, "mijoz_id": I["m2"]}, headers=h["sot"]), 400)
        r = await c.get(f"/buyurtmalar/{b['id']}", headers=h["bos"])
        tekshir(f"sotilgan: {r.json()['sotilgan']}", r.json()["sotilgan"] == 100)
        t("admin: mato kirim 50 kg", await c.post("/ombor/mato-kirim", json={"mato_id": I["mato"], "miqdor": "50"}, headers=h["admin"]), 201)
        r = t("admin: buyurtma uchun bichuvga 20 kg", await c.post("/ombor/bichuvga", json={"mato_id": I["mato"], "miqdor": "20", "buyurtma_id": b["id"]}, headers=h["admin"]), 201)
        tekshir("mato harakati buyurtmaga bog'landi", r.json()["buyurtma_id"] == b["id"])

        print("--- Muddat, tahrir, holat ---")
        r = t("bos: muddat kecha bo'ldi", await c.put(f"/buyurtmalar/{b['id']}", json={"muddat": (bugun() - timedelta(days=1)).isoformat()}, headers=h["bos"]), 200)
        tekshir("kechikkan = true", r.json()["kechikkan"] is True)
        r = t("bos: tarkibni almashtirish (XL 150)", await c.put(f"/buyurtmalar/{b['id']}", json={"tarkib": [{**tarkib[0], "soni": 150}]}, headers=h["bos"]), 200)
        tekshir(f"reja qayta hisoblandi: {r.json()['reja_soni']}, foiz {r.json()['foiz']}", r.json()["reja_soni"] == 150 and r.json()["foiz"] == 80.0)
        t("admin: buyurtmani tahrirlash", await c.put(f"/buyurtmalar/{b['id']}", json={"izoh": "x"}, headers=h["admin"]), 403)
        r = t("bos: holat = tugadi", await c.put(f"/buyurtmalar/{b['id']}", json={"holat": "tugadi"}, headers=h["bos"]), 200)
        tekshir("tugagach kechikkan emas", r.json()["kechikkan"] is False)
        t("tugagan buyurtmaga ish yozish", await c.post("/ish-yozuvlari", json={**ish, "bolim_id": I["qadoq"], "razmer_id": I["xl"], "soni": 1}, headers=h["admin"]), 400)
        t("tugagan buyurtmani mijozga berish (ruxsat)", await c.post("/sotuvlar", json={**sot, "soni": 10}, headers=h["sot"]), 201)
        t("bos: holat = bekor", await c.put(f"/buyurtmalar/{b['id']}", json={"holat": "bekor"}, headers=h["bos"]), 200)
        t("bekor buyurtmadan sotish", await c.post("/sotuvlar", json={**sot, "soni": 1}, headers=h["sot"]), 400)
        r = await c.get("/buyurtmalar", headers=h["bos"])
        tekshir("faol ro'yxatda bekor buyurtma yo'q", all(x["id"] != b["id"] for x in r.json()))

        print("--- O'chirish ---")
        t("bog'langan buyurtmani o'chirish", await c.delete(f"/buyurtmalar/{b['id']}", headers=h["bos"]), 409)
        r = await c.post("/buyurtmalar", json={"model_id": I["mb"], "reja_soni": 10}, headers=h["bos"])
        t("bo'sh buyurtmani o'chirish", await c.delete(f"/buyurtmalar/{r.json()['id']}", headers=h["bos"]), 204)


async def test_buyurtmalar():
    try:
        await main()
    finally:
        await tozala()
        await engine.dispose()
    xulosa()
