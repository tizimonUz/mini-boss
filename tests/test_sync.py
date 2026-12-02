"""Offline sinxronizatsiya: /sync/pull (rollar bo'yicha), /sync/push (offline navbat), takror yuborish, o'chirilganlar."""
import uuid
from datetime import datetime, timedelta

import httpx
from sqlalchemy import delete, func, select, text, update

from app.database import SessionLocal, engine
from app.database.config import settings
from app.main import app
from app.models import (Bolim, BoshqaruvchiBolim, Buyurtma, Foydalanuvchi, IshYozuvi, MahsulotTuri, Mijoz, Model, Rang,
                        Sotuv)
from app.models.enums import Rol
from app.utils.deps import kirish_limiti
from app.utils.security import bugun, parol_hash
from tests.yordamchi import t, tekshir, xulosa

P = "sinov_parol_123"
TEL = {"bos": "+998000000091", "admin": "+998000000092", "sot": "+998000000093", "sot2": "+998000000094",
       "tik": "+998000000095", "tik2": "+998000000096"}


async def tozala():
    async with SessionLocal() as db:
        idlar = select(Foydalanuvchi.id).where(Foydalanuvchi.telefon.like("+998000000%"))
        await db.execute(delete(Sotuv).where(Sotuv.bergan_id.in_(idlar)))
        await db.execute(delete(IshYozuvi).where(IshYozuvi.yozgan_id.in_(idlar)))
        await db.execute(delete(Buyurtma).where(Buyurtma.model_id.in_(select(Model.id).where(Model.nomi.like("Sinov%")))))
        await db.execute(delete(Mijoz).where(Mijoz.nomi.like("Sinov%")))
        for j in (Model, MahsulotTuri, Rang):
            await db.execute(delete(j).where(j.nomi.like("Sinov%")))
        await db.execute(delete(Foydalanuvchi).where(Foydalanuvchi.telefon.like("+998000000%")))
        await db.execute(delete(Bolim).where(Bolim.nomi.like("Sinov%")))
        await db.commit()


async def main():
    await tozala()
    async with SessionLocal() as db:
        tikuv, qadoq = Bolim(nomi="Sinov Tikuv"), Bolim(nomi="Sinov Qadoqlash", yakuniy_bosqich=True)
        m, tr, eski_rang = Model(nomi="Sinov Futbolka"), MahsulotTuri(nomi="Sinov Erkak"), Rang(nomi="Sinov Eski rang")
        db.add_all([tikuv, qadoq, m, tr, eski_rang])
        await db.flush()
        u = {}
        for k, rol in {"bos": Rol.bos, "admin": Rol.boshqaruvchi, "sot": Rol.sotuvchi, "sot2": Rol.sotuvchi,
                       "tik": Rol.tikuvchi, "tik2": Rol.tikuvchi}.items():
            u[k] = Foydalanuvchi(fio=f"Sinov {k}", telefon=TEL[k], parol_hash=parol_hash(P), rol=rol,
                                 bolim_id=(tikuv.id if k == "tik" else qadoq.id) if rol == Rol.tikuvchi else None)
            db.add(u[k])
        await db.flush()
        db.add(BoshqaruvchiBolim(boshqaruvchi_id=u["admin"].id, bolim_id=tikuv.id))  # admin: faqat Tikuv
        await db.commit()
        U = {k: v.id for k, v in u.items()}
        I = {"tikuv": tikuv.id, "qadoq": qadoq.id, "m": m.id, "tr": tr.id, "eski_rang": eski_rang.id}
        # Bu rang 1 soat oldin o'zgargan deb belgilanadi: keyingi (incremental) pull'da kelmasligi kerak
        await db.execute(update(Rang).where(Rang.id == I["eski_rang"]).values(yangilangan=text("NOW() - INTERVAL 1 HOUR")))
        await db.commit()
    mah = {"model_id": I["m"], "tur_id": I["tr"]}
    kecha = (bugun() - timedelta(days=1)).isoformat()

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        h = {}
        for k in TEL:
            if k.startswith("tik"):
                continue  # tikuvchi ilovaga kirmaydi
            kirish_limiti._urinishlar.clear()
            r = await c.post("/auth/kirish", json={"telefon": TEL[k], "parol": P})
            h[k] = {"Authorization": f"Bearer {r.json()['access_token']}"}

        async def pull(kim, since=None):
            r = await c.get("/sync/pull", params={"kursor": since} if since else {}, headers=h[kim])
            assert r.status_code == 200, r.text
            return r.json()

        # Ma'lumot: Tikuvda 20 ta (tik), Qadoqlashda 50 ta (tik2) — omborga 50 tushadi
        t("admin: Tikuvga 20 ta", await c.post("/ish-yozuvlari", json={**mah, "ishchi_id": U["tik"], "bolim_id": I["tikuv"], "soni": 20}, headers=h["admin"]), 201)
        t("bos: Qadoqlashga 50 ta", await c.post("/ish-yozuvlari", json={**mah, "ishchi_id": U["tik2"], "bolim_id": I["qadoq"], "soni": 50}, headers=h["bos"]), 201)
        t("bos: 2020-yilgi eski yozuv", await c.post("/ish-yozuvlari", json={**mah, "ishchi_id": U["tik"], "bolim_id": I["tikuv"], "soni": 7, "sana": "2020-05-05"}, headers=h["bos"]), 201)

        print("--- Birinchi pull: har bir rol faqat o'zinikini oladi ---")
        p_bos, p_adm, p_sot = await pull("bos"), await pull("admin"), await pull("sot")
        tekshir(f"bos: {len(p_bos['jadvallar'])} ta jadval", set(p_bos["jadvallar"]) >= {"sotuvlar", "ish_yozuvlari", "matolar", "mato_harakatlari", "buyurtmalar", "mijozlar"})
        tekshir(f"sotuvchi jadvallari: {sorted(p_sot['jadvallar'])}", not ({"ish_yozuvlari", "matolar", "mato_harakatlari", "bolimlar"} & set(p_sot["jadvallar"])))
        tekshir("admin: faqat o'z bo'limi (Tikuv) yozuvlari, narxsiz", all(x["bolim_id"] == I["tikuv"] and "narx" not in x for x in p_adm["jadvallar"]["ish_yozuvlari"]) and p_adm["jadvallar"]["ish_yozuvlari"])
        adm_f = {x["id"]: x for x in p_adm["jadvallar"]["foydalanuvchilar"]}
        tekshir("admin: o'zi + o'z bo'limidagi tikuvchi, boshqa bo'lim tikuvchisi yo'q", U["tik"] in adm_f and U["tik2"] not in adm_f and U["admin"] in adm_f)
        tekshir("admin tikuvchining telefonini ko'rmaydi", "telefon" not in adm_f[U["tik"]])
        tekshir("bos ish yozuvlarida narx bor", all("narx" in x for x in p_bos["jadvallar"]["ish_yozuvlari"]))
        tekshir("birinchi sinxronda 2020-yilgi eski yozuv berilmadi (oyna 60 kun)", all(x["sana"] != "2020-05-05" for x in p_bos["jadvallar"]["ish_yozuvlari"]))
        tekshir("parol_hash hech qayerda yo'q", "parol_hash" not in str(p_bos))
        r = await c.get("/sync/pull", params={"kursor": "2000-01-01T00:00:00"}, headers=h["bos"])
        tekshir("since berilsa, eski yozuv ham keladi", any(x["sana"] == "2020-05-05" for x in r.json()["jadvallar"]["ish_yozuvlari"]))
        t("tokensiz pull", await c.get("/sync/pull"), 401)
        kursor_sot = p_sot["keyingi_kursor"]

        print("--- Offline navbat: sotuvchi 2 kun internetsiz ishladi ---")
        mu, s1, s2, s3 = (str(uuid.uuid4()) for _ in range(4))
        navbat = {"amallar": [
            {"id": "1", "usul": "POST", "yol": "/mijozlar", "malumot": {"uuid": mu, "nomi": "Sinov Offline do'kon"}},
            {"id": "2", "usul": "POST", "yol": "/sotuvlar", "malumot": {**mah, "uuid": s1, "soni": 10, "mijoz_uuid": mu, "sana": kecha, "izoh": "offline"}},
            {"id": "3", "usul": "POST", "yol": "/sotuvlar", "malumot": {**mah, "uuid": s2, "soni": 100}},
            {"id": "4", "usul": "POST", "yol": "/foydalanuvchilar", "malumot": {"fio": "Hack", "telefon": "+998000000097", "parol": "12345678", "rol": "bos"}},
            {"id": "5", "usul": "POST", "yol": "/sotuvlar", "malumot": {**mah, "uuid": s3, "soni": 1, "sana": (bugun() - timedelta(days=5)).isoformat()}},
        ]}
        r = t("sotuvchi: /sync/push (5 ta amal)", await c.post("/sync/push", json=navbat, headers=h["sot"]), 200)
        n = {x["id"]: x for x in r.json()["natijalar"]}
        tekshir(f"holatlar: {[(k, v['holat'], v['status_code']) for k, v in n.items()]}",
                [n[k]["holat"] for k in "12345"] == ["ok", "ok", "rad_etildi", "rad_etildi", "rad_etildi"])
        tekshir("offline mijozga offline sotuv bog'landi (mijoz_uuid → id)", n["2"]["javob"]["mijoz_id"] == n["1"]["javob"]["id"])
        tekshir(f"kechagi sana qabul qilindi: {n['2']['javob']['sana']}", n["2"]["javob"]["sana"] == kecha)
        tekshir(f"omborda yetmagan sotuv rad etildi: {n['3']['javob']['detail'][:40]}", n["3"]["status_code"] == 400)
        tekshir("offline navbat orqali xodim qo'shib bo'lmaydi", n["4"]["status_code"] == 403)
        tekshir("5 kun oldingi sana rad etildi (chegara 3 kun)", n["5"]["status_code"] == 403)
        r = t("xuddi shu navbat qayta yuborildi (internet uzilgan edi)", await c.post("/sync/push", json=navbat, headers=h["sot"]), 200)
        n2 = {x["id"]: x for x in r.json()["natijalar"]}
        tekshir("takrorda mijoz va sotuv o'sha-o'sha (yangi yaratilmadi)", n2["1"]["javob"]["id"] == n["1"]["javob"]["id"] and n2["2"]["javob"]["id"] == n["2"]["javob"]["id"])
        async with SessionLocal() as db:
            soni = await db.scalar(select(func.count()).where(Sotuv.bergan_id == U["sot"]))
        tekshir(f"bazada sotuvchining sotuvlari: {soni} ta (ikki marta tushmadi)", soni == 1)
        t("soxta 'ichki' sarlavha bilan kechagi sana", await c.post("/sotuvlar", json={**mah, "soni": 1, "sana": kecha}, headers={**h["sot"], "X-Ichki-Sync": "soxta"}), 403)
        r = t("boshqaruvchi offline navbat orqali bos amali (ishbay narx)", await c.post("/sync/push", json={"amallar": [{"id": "x", "usul": "POST", "yol": "/ishbay-narxlar", "malumot": {"model_id": I["m"], "tur_id": I["tr"], "bolim_id": I["tikuv"], "narx": "1"}}]}, headers=h["admin"]), 200)
        tekshir(f"boshqaruvchiga ruxsatsiz amal rad etildi: {r.json()['natijalar'][0]['holat']}", r.json()["natijalar"][0]["holat"] == "rad_etildi")
        t("201 ta amal (chegara 200)", await c.post("/sync/push", json={"amallar": [{"id": str(i), "usul": "DELETE", "yol": "/sotuvlar/1"} for i in range(201)]}, headers=h["sot"]), 422)

        print("--- Keyingi pull: faqat yangilari ---")
        p = await pull("sot", kursor_sot)
        tekshir("sotuvchi o'z offline sotuvini oladi", any(x["uuid"] == s1 for x in p["jadvallar"]["sotuvlar"]))
        tekshir("yangi mijoz keldi", any(x["uuid"] == mu for x in p["jadvallar"]["mijozlar"]))
        tekshir("birinchi pull'da eski rang bor edi", any(x["id"] == I["eski_rang"] for x in p_sot["jadvallar"]["ranglar"]))
        tekshir("keyingi pull'da 1 soat oldin o'zgargan rang qayta kelmadi", all(x["id"] != I["eski_rang"] for x in p["jadvallar"]["ranglar"]))
        p2 = await pull("sot2", kursor_sot)
        tekshir("boshqa sotuvchi bu sotuvni olmaydi, mijozni oladi", not any(x["uuid"] == s1 for x in p2["jadvallar"]["sotuvlar"]) and any(x["uuid"] == mu for x in p2["jadvallar"]["mijozlar"]))

        print("--- O'chirilganlar ---")
        kursor = (await pull("sot"))["keyingi_kursor"]
        t("bos: sotuvni o'chirdi (yumshoq)", await c.delete(f"/sotuvlar/{n['2']['javob']['id']}", headers=h["bos"]), 204)
        mid2 = (await c.post("/modellar", json={"nomi": "Sinov Vaqtinchalik"}, headers=h["bos"])).json()["id"]
        t("bos: modelni butunlay o'chirdi", await c.delete(f"/modellar/{mid2}", headers=h["bos"]), 204)
        p = await pull("sot", kursor)
        s = next((x for x in p["jadvallar"]["sotuvlar"] if x["uuid"] == s1), None)
        tekshir(f"o'chirilgan sotuv 'ochirilgan' belgisi bilan keldi: {s and s['ochirilgan']}", s and s["ochirilgan"])
        tekshir(f"o'chirilgan model ochirilganlar ro'yxatida: {p['ochirilganlar']}", mid2 in p["ochirilganlar"].get("modellar", []))

        print("--- Buyurtma tarkibi ---")
        r = await c.post("/buyurtmalar", json={"model_id": I["m"], "tarkib": [{"tur_id": I["tr"], "soni": 30}]}, headers=h["bos"])
        await c.put(f"/buyurtmalar/{r.json()['id']}", json={"tarkib": [{"tur_id": I["tr"], "soni": 45}]}, headers=h["bos"])
        p = await pull("sot", kursor)
        b = next((x for x in p["jadvallar"]["buyurtmalar"] if x["id"] == r.json()["id"]), None)
        tekshir(f"buyurtma yangi tarkib bilan keldi: {b and b['tarkib']}", b and b["tarkib"][0]["soni"] == 45 and b["reja_soni"] == 45)

        print("--- Katta hajm: bo'lib-bo'lib olish ---")
        eski = settings.SYNC_JADVAL_LIMIT
        settings.SYNC_JADVAL_LIMIT = 1
        try:
            since, yigildi, qadam = None, set(), 0
            while qadam < 50:
                qadam += 1
                p = await pull("bos", since)
                yigildi |= {x["id"] for x in p["jadvallar"].get("ish_yozuvlari", [])}
                since = p["keyingi_kursor"]
                if not p["yana_bor"]:
                    break
        finally:
            settings.SYNC_JADVAL_LIMIT = eski
        tekshir(f"limit=1 bilan {qadam} qadamda hammasi yig'ildi: {len(yigildi)} ta ish yozuvi", len(yigildi) >= 2 and qadam > 1)


async def test_sync():
    try:
        await main()
    finally:
        await tozala()
        await engine.dispose()
    xulosa()
