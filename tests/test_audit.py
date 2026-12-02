"""Audit jurnali sinovi. Barcha sinov ma'lumotlari oxirida o'chiriladi."""
import asyncio
from datetime import date

import httpx
from sqlalchemy import delete, func, select

from app.database import SessionLocal, engine
from app.main import app
from app.models import (AuditJurnali, Bolim, BoshqaruvchiBolim, Foydalanuvchi, IshYozuvi, MahsulotTuri, Model,
                        OylikDavri, OylikHisobi, OylikTolovi)
from app.models.enums import Rol
from app.utils.deps import kirish_limiti
from app.utils.security import parol_hash

from tests.yordamchi import t, tekshir, xulosa

P = "sinov_parol_123"
TEL = {"bos": "+998000000061", "admin": "+998000000062", "tik": "+998000000063"}


async def tozala():
    async with SessionLocal() as db:
        davrlar = select(OylikDavri.id).where(OylikDavri.boshlanish < date(2021, 1, 1))
        await db.execute(delete(OylikTolovi).where(OylikTolovi.davr_id.in_(davrlar)))
        await db.execute(delete(OylikHisobi).where(OylikHisobi.davr_id.in_(davrlar)))
        await db.execute(delete(OylikDavri).where(OylikDavri.boshlanish < date(2021, 1, 1)))
        idlar = select(Foydalanuvchi.id).where(Foydalanuvchi.telefon.like("+998000000%"))
        await db.execute(delete(IshYozuvi).where(IshYozuvi.yozgan_id.in_(idlar)))
        for j in (Model, MahsulotTuri):
            await db.execute(delete(j).where(j.nomi.like("Sinov%")))
        await db.execute(delete(Foydalanuvchi).where(Foydalanuvchi.telefon.like("+998000000%")))
        await db.execute(delete(Bolim).where(Bolim.nomi.like("Sinov%")))
        await db.commit()


async def jurnal(db_filtr):
    async with SessionLocal() as db:
        return (await db.execute(select(AuditJurnali).where(*db_filtr).order_by(AuditJurnali.id))).scalars().all()


async def main():
    await tozala()
    async with SessionLocal() as db:
        boshlash_id = await db.scalar(select(func.coalesce(func.max(AuditJurnali.id), 0)))
        bolim, m, tr = Bolim(nomi="Sinov Tikuv"), Model(nomi="Sinov Futbolka"), MahsulotTuri(nomi="Sinov Erkak")
        db.add_all([bolim, m, tr])
        await db.flush()
        u = {}
        for k, rol in {"bos": Rol.bos, "admin": Rol.boshqaruvchi, "tik": Rol.tikuvchi}.items():
            u[k] = Foydalanuvchi(fio=f"Sinov {k}", telefon=TEL[k], parol_hash=parol_hash(P), rol=rol,
                                 bolim_id=bolim.id if rol == Rol.tikuvchi else None)
            db.add(u[k])
        await db.flush()
        db.add(BoshqaruvchiBolim(boshqaruvchi_id=u["admin"].id, bolim_id=bolim.id))
        await db.commit()
        U = {k: v.id for k, v in u.items()}
        I = {"bolim": bolim.id, "model": m.id, "tur": tr.id}
    yangi = (AuditJurnali.id > boshlash_id,)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        print("--- Kirish ---")
        kirish_limiti._urinishlar.clear()
        await c.post("/auth/kirish", json={"telefon": "+998000000099", "parol": "x"})
        await c.post("/auth/kirish", json={"telefon": TEL["admin"], "parol": "xato_parol"})
        h = {}
        for k in TEL:
            if k.startswith("tik"):
                continue  # tikuvchi ilovaga kirmaydi
            kirish_limiti._urinishlar.clear()
            r = await c.post("/auth/kirish", json={"telefon": TEL[k], "parol": P, "qurilma": f"Sinov {k}"})
            h[k] = {"Authorization": f"Bearer {r.json()['access_token']}"}
        xatolar = await jurnal(yangi + (AuditJurnali.amal == "kirish_xato",))
        tekshir(f"2 ta xato urinish yozildi: {[x.yangi_qiymat['sabab'] for x in xatolar]}", len(xatolar) == 2)
        tekshir("yo'q telefon: foydalanuvchi bo'sh, telefon saqlangan", xatolar[0].foydalanuvchi_id is None and xatolar[0].yangi_qiymat["telefon"] == "+998000000099")
        tekshir("noto'g'ri parol: kimga urinilgani ma'lum", xatolar[1].foydalanuvchi_id == U["admin"])
        kirishlar = await jurnal(yangi + (AuditJurnali.amal == "kirish",))
        tekshir(f"2 ta muvaffaqiyatli kirish (tikuvchi kirmaydi), qurilma bilan: {kirishlar[0].yangi_qiymat}", len(kirishlar) == 2 and kirishlar[0].yangi_qiymat["qurilma"])
        shovqin = await jurnal(yangi + (AuditJurnali.amal == "ozgartirish", AuditJurnali.jadval == "foydalanuvchilar"))
        tekshir("'oxirgi kirish vaqti' o'zgarishi jurnalga tushmadi (shovqin)", shovqin == [])

        print("--- Avtomatik: qo'shish, o'zgartirish, o'chirish ---")
        r = await c.post("/ish-yozuvlari", json={"ishchi_id": U["tik"], "bolim_id": I["bolim"], "model_id": I["model"], "tur_id": I["tur"], "soni": 50}, headers=h["admin"])
        yid = r.json()["id"]
        await c.put(f"/ish-yozuvlari/{yid}", json={"soni": 80}, headers=h["admin"])
        await c.delete(f"/ish-yozuvlari/{yid}", headers=h["admin"])
        tarix = await jurnal(yangi + (AuditJurnali.jadval == "ish_yozuvlari", AuditJurnali.yozuv_id == yid))
        tekshir(f"ish yozuvi tarixi: {[x.amal.value for x in tarix]}", [x.amal.value for x in tarix] == ["qoshish", "ozgartirish", "ochirish"])
        tekshir(f"kim: admin, IP bor: {tarix[0].ip_manzil}", all(x.foydalanuvchi_id == U["admin"] for x in tarix) and tarix[0].ip_manzil)
        tekshir(f"qo'shishda yangi qiymat: soni={tarix[0].yangi_qiymat.get('soni')}", tarix[0].yangi_qiymat["soni"] == 50)
        tekshir(f"o'zgartirishda: {tarix[1].eski_qiymat} → {tarix[1].yangi_qiymat}", tarix[1].eski_qiymat == {"soni": 50} and tarix[1].yangi_qiymat == {"soni": 80})

        print("--- Parollar jurnalga tushmaydi ---")
        await c.put(f"/foydalanuvchilar/{U['tik']}/parol", json={"yangi_parol": "yangi_parol_456"}, headers=h["bos"])
        p = await jurnal(yangi + (AuditJurnali.jadval == "foydalanuvchilar", AuditJurnali.yozuv_id == U["tik"], AuditJurnali.amal == "ozgartirish"))
        tekshir(f"parol tiklash yozildi, lekin yashirin: {p[-1].yangi_qiymat if p else None}", p and p[-1].yangi_qiymat.get("parol_hash") == "***")
        hammasi = await jurnal(yangi)
        tekshir("jurnalning hech bir joyida parol hash'i yo'q", not any("$argon2" in str(x.eski_qiymat) + str(x.yangi_qiymat) for x in hammasi))

        print("--- Oylik: to'lov yoziladi, avtomatik qayta hisob yozilmaydi ---")
        await c.post("/ish-yozuvlari", json={"ishchi_id": U["tik"], "bolim_id": I["bolim"], "model_id": I["model"], "tur_id": I["tur"], "soni": 10, "sana": "2020-03-05"}, headers=h["bos"])
        did = (await c.post("/oylik/davrlar", json={"boshlanish": "2020-03-01", "tugash": "2020-03-15"}, headers=h["bos"])).json()["id"]
        for _ in range(3):
            await c.get(f"/oylik/davrlar/{did}", headers=h["bos"])
        hisob = await jurnal(yangi + (AuditJurnali.jadval == "oylik_hisoblari",))
        tekshir("3 marta ko'rilganda oylik qayta hisobi jurnalga tushmadi", hisob == [])
        await c.post("/oylik/tolovlar", json={"davr_id": did, "ishchi_id": U["tik"], "summa": "100000", "tolov_turi": "avans"}, headers=h["bos"])
        tol = await jurnal(yangi + (AuditJurnali.amal == "tolov",))
        tekshir(f"to'lov: {tol[0].yangi_qiymat.get('summa') if tol else None} so'm, kim: bos", tol and float(tol[0].yangi_qiymat["summa"]) == 100000 and tol[0].foydalanuvchi_id == U["bos"])

        print("--- Bekor bo'lgan amal jurnalga tushmaydi ---")
        oldin = len(await jurnal(yangi + (AuditJurnali.jadval == "modellar",)))
        await c.post("/modellar", json={"nomi": "Sinov Futbolka"}, headers=h["bos"])  # takror nom → 409, rollback
        tekshir("409 bo'lgan model qo'shish jurnalga yozilmadi", len(await jurnal(yangi + (AuditJurnali.jadval == "modellar",))) == oldin)

        print("--- Chiqish va ko'rish huquqi ---")
        t("admin: jurnalni ko'rish", await c.get("/audit-jurnali", headers=h["admin"]), 403)
        await c.post("/auth/chiqish", headers=h["admin"])
        tekshir("chiqish yozildi", len(await jurnal(yangi + (AuditJurnali.amal == "chiqish",))) == 1)
        r = t("bos: ish yozuvi tarixi", await c.get(f"/audit-jurnali?jadval=ish_yozuvlari&yozuv_id={yid}", headers=h["bos"]), 200)
        tekshir(f"bosga 3 ta yozuv, fio bilan: {r.json()[0]['fio'] if r.json() else None}", len(r.json()) == 3 and r.json()[0]["fio"] == "Sinov admin")
        r = t("bos: xato kirishlar", await c.get("/audit-jurnali?amal=kirish_xato", headers=h["bos"]), 200)
        tekshir("filtr ishlaydi", all(x["amal"] == "kirish_xato" for x in r.json()) and len(r.json()) >= 2)
        t("jurnal yozuvini o'chirish (endpoint yo'q)", await c.delete("/audit-jurnali/1", headers=h["bos"]), 404)
        t("jurnal yozuvini o'zgartirish (endpoint yo'q)", await c.put("/audit-jurnali/1", json={}, headers=h["bos"]), 404)


async def test_audit():
    try:
        await main()
    finally:
        await tozala()
        await engine.dispose()
    xulosa()
