"""Hisobotlar, panellar va Excel sinovi. Barcha sinov ma'lumotlari oxirida o'chiriladi."""
import asyncio
from datetime import date, timedelta
from io import BytesIO

import httpx
from openpyxl import load_workbook
from sqlalchemy import delete, select

from app.database import SessionLocal, engine
from app.main import app
from app.models import (Bolim, BoshqaruvchiBolim, Buyurtma, Foydalanuvchi, IshbayNarx, IshYozuvi, MahsulotTuri,
                        Mato, MatoHarakati, Mijoz, Model, OylikDavri, OylikHisobi, OylikTolovi, Sotuv)
from app.models.enums import Rol
from app.utils.deps import kirish_limiti
from app.utils.security import bugun, parol_hash

from tests.yordamchi import t, tekshir, xulosa

P = "sinov_parol_123"
TEL = {"bos": "+998000000071", "admin": "+998000000072", "sot": "+998000000073", "tik": "+998000000074"}


async def tozala():
    async with SessionLocal() as db:
        davrlar = select(OylikDavri.id).where(OylikDavri.boshlanish < date(2021, 1, 1))
        await db.execute(delete(OylikTolovi).where(OylikTolovi.davr_id.in_(davrlar)))
        await db.execute(delete(OylikHisobi).where(OylikHisobi.davr_id.in_(davrlar)))
        await db.execute(delete(OylikDavri).where(OylikDavri.boshlanish < date(2021, 1, 1)))
        idlar = select(Foydalanuvchi.id).where(Foydalanuvchi.telefon.like("+998000000%"))
        await db.execute(delete(Sotuv).where(Sotuv.bergan_id.in_(idlar)))
        await db.execute(delete(IshYozuvi).where(IshYozuvi.yozgan_id.in_(idlar)))
        await db.execute(delete(MatoHarakati).where(MatoHarakati.yaratgan_id.in_(idlar)))
        modellar = select(Model.id).where(Model.nomi.like("Sinov%"))
        await db.execute(delete(Buyurtma).where(Buyurtma.model_id.in_(modellar)))
        await db.execute(delete(IshbayNarx).where(IshbayNarx.model_id.in_(modellar)))
        await db.execute(delete(Mato).where(Mato.nomi.like("Sinov%")))
        await db.execute(delete(Mijoz).where(Mijoz.nomi.like("%Sinov%")))
        for j in (Model, MahsulotTuri):
            await db.execute(delete(j).where(j.nomi.like("Sinov%")))
        await db.execute(delete(Foydalanuvchi).where(Foydalanuvchi.telefon.like("+998000000%")))
        await db.execute(delete(Bolim).where(Bolim.nomi.like("Sinov%")))
        await db.commit()


def xlsx(r):
    return load_workbook(BytesIO(r.content))


async def main():
    await tozala()
    async with SessionLocal() as db:
        tikuv, qadoq = Bolim(nomi="Sinov Tikuv", tartib=1), Bolim(nomi="Sinov Qadoqlash", tartib=2, yakuniy_bosqich=True)
        m, tr = Model(nomi="Sinov Futbolka"), MahsulotTuri(nomi="Sinov Erkak")
        xavfli_mijoz = Mijoz(nomi='=HYPERLINK("http://yomon.uz","Sinov bosing")')
        mato = Mato(nomi="Sinov Kulirka")
        db.add_all([tikuv, qadoq, m, tr, xavfli_mijoz, mato])
        await db.flush()
        u = {}
        for k, rol in {"bos": Rol.bos, "admin": Rol.boshqaruvchi, "sot": Rol.sotuvchi, "tik": Rol.tikuvchi}.items():
            u[k] = Foydalanuvchi(fio=f"Sinov {k}", telefon=TEL[k], parol_hash=parol_hash(P), rol=rol,
                                 bolim_id=tikuv.id if rol == Rol.tikuvchi else None)
            db.add(u[k])
        await db.flush()
        db.add(BoshqaruvchiBolim(boshqaruvchi_id=u["admin"].id, bolim_id=tikuv.id))  # admin faqat Tikuv
        await db.commit()
        I = dict(tikuv=tikuv.id, qadoq=qadoq.id, m=m.id, tr=tr.id, mijoz=xavfli_mijoz.id, mato=mato.id, tik=u["tik"].id)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        h = {}
        for k in TEL:
            if k.startswith("tik"):
                continue  # tikuvchi ilovaga kirmaydi
            kirish_limiti._urinishlar.clear()
            r = await c.post("/auth/kirish", json={"telefon": TEL[k], "parol": P})
            h[k] = {"Authorization": f"Bearer {r.json()['access_token']}"}

        print("--- Ma'lumot tayyorlash (bugun) ---")
        mah = {"model_id": I["m"], "tur_id": I["tr"]}
        await c.post("/ishbay-narxlar", json={**mah, "bolim_id": I["tikuv"], "narx": "2000", "amal_boshi": "2020-01-01"}, headers=h["bos"])
        rb = await c.post("/buyurtmalar", json={"model_id": I["m"], "reja_soni": 200, "mijoz_id": I["mijoz"]}, headers=h["bos"])
        b = rb.json()
        t("admin: Tikuv 50 ta", await c.post("/ish-yozuvlari", json={**mah, "ishchi_id": I["tik"], "bolim_id": I["tikuv"], "soni": 50}, headers=h["admin"]), 201)
        t("bos: Qadoqlash 60 ta (narxsiz, buyurtma)", await c.post("/ish-yozuvlari", json={**mah, "ishchi_id": I["tik"], "bolim_id": I["qadoq"], "soni": 60, "buyurtma_id": b["id"]}, headers=h["bos"]), 201)
        t("sotuvchi: 40 ta sotdi (izohda formula)", await c.post("/sotuvlar", json={**mah, "soni": 40, "buyurtma_id": b["id"], "izoh": "=1+1"}, headers=h["sot"]), 201)
        sid = (await c.get("/sotuvlar", headers=h["bos"])).json()[0]["id"]
        await c.put(f"/sotuvlar/{sid}", json={"narx": "25000"}, headers=h["bos"])
        await c.post("/ombor/mato-kirim", json={"mato_id": I["mato"], "miqdor": "100", "narx": "30000"}, headers=h["admin"])
        await c.post("/ombor/bichuvga", json={"mato_id": I["mato"], "miqdor": "70"}, headers=h["admin"])

        print("--- Kim nimani ko'ra oladi ---")
        for rol, yol, kod in [
            ("sot", "/panel/bos", 403), ("sot", "/hisobotlar/sotuv", 403), ("sot", "/hisobotlar/ishlab-chiqarish", 403),
            ("admin", "/panel/bos", 403), ("admin", "/hisobotlar/sotuv", 403), ("admin", "/hisobotlar/mato", 403),
            ("admin", "/hisobotlar/ishlab-chiqarish/excel", 403), ("admin", "/oylik/davrlar/1/excel", 403),
        ]:
            t(f"{rol}: {yol}", await c.get(yol, headers=h[rol]), kod)

        print("--- Bos bosh sahifasi ---")
        r = t("bos: /panel/bos", await c.get("/panel/bos", headers=h["bos"]), 200)
        p = r.json()
        bol = {x["nomi"]: x for x in p["bolimlar"]}
        tekshir(f"Sinov Tikuv {bol['Sinov Tikuv']['dona']}, Sinov Qadoqlash {bol['Sinov Qadoqlash']['dona']}", bol["Sinov Tikuv"]["dona"] == 50 and bol["Sinov Qadoqlash"]["dona"] == 60)
        tekshir(f"ishbay summa (bosga): Tikuv {bol['Sinov Tikuv']['summa']}", float(bol["Sinov Tikuv"]["summa"]) == 100000)
        bb = next(x for x in p["buyurtmalar"] if x["id"] == b["id"])
        tekshir(f"Заказ {bb['tayyor']}/{bb['reja_soni']}, {bb['foiz']}%", bb["tayyor"] == 60 and bb["foiz"] == 30.0)
        tekshir(f"Сотувга: {p['sotuv']['dona']} дона, {p['sotuv']['summa']} сўм", p["sotuv"]["dona"] == 40 and float(p["sotuv"]["summa"]) == 1000000)
        tekshir(f"omborda tayyor: {p['tayyor_mahsulot_omborda']}, narxsiz yozuvlar: {p['narxsiz_ish_yozuvlari']}", p["tayyor_mahsulot_omborda"] == 20 and p["narxsiz_ish_yozuvlari"] == 1)

        print("--- Admin va sotuvchi bosh sahifasi ---")
        r = t("admin: /panel/admin", await c.get("/panel/admin", headers=h["admin"]), 200)
        tekshir(f"'{r.json()['yozuvlar_soni']} ёзув · {r.json()['jami_dona']} дона', faqat o'z bo'limi: {[x['nomi'] for x in r.json()['bolimlar']]}",
                r.json()["yozuvlar_soni"] == 1 and r.json()["jami_dona"] == 50 and [x["nomi"] for x in r.json()["bolimlar"]] == ["Sinov Tikuv"])
        tekshir("adminga summa maydoni umuman kelmaydi", "summa" not in r.text)
        r = t("sotuvchi: /panel/sotuvchi", await c.get("/panel/sotuvchi", headers=h["sot"]), 200)
        tekshir(f"sotuvchi: {r.json()['sotuv']['dona']} дона, summa ko'rinmaydi", r.json()["sotuv"]["dona"] == 40 and "summa" not in r.text)

        print("--- Hisobotlar ---")
        r = t("admin: ishlab chiqarish", await c.get("/hisobotlar/ishlab-chiqarish", headers=h["admin"]), 200)
        tekshir("admin: faqat o'z bo'limi, summa maydoni umuman yo'q", [x["nomi"] for x in r.json()["bolimlar"]] == ["Sinov Tikuv"] and "summa" not in r.text)
        r = t("bos: ishlab chiqarish", await c.get("/hisobotlar/ishlab-chiqarish", headers=h["bos"]), 200)
        tekshir(f"bos: jami {r.json()['jami_dona']} dona, {r.json()['jami_summa']} so'm", r.json()["jami_dona"] >= 110)
        r = t("bos: sotuv hisoboti", await c.get("/hisobotlar/sotuv", headers=h["bos"]), 200)
        mj = next(x for x in r.json()["mijozlar"] if x["id"] == I["mijoz"])
        tekshir(f"mijoz bo'yicha: {mj['dona']} dona, {mj['summa']}", mj["dona"] == 40 and float(mj["summa"]) == 1000000)
        r = t("bos: mato hisoboti", await c.get("/hisobotlar/mato", headers=h["bos"]), 200)
        mt = next(x for x in r.json()["matolar"] if x["mato_id"] == I["mato"])
        tekshir(f"mato: kirim {mt['kirim']} ({mt['kirim_summa']} so'm), bichuvga {mt['bichuvga']}, qoldiq {mt['hozirgi_qoldiq']}",
                float(mt["kirim_summa"]) == 3000000 and float(mt["hozirgi_qoldiq"]) == 30)
        t("teskari sanalar", await c.get("/hisobotlar/sotuv?dan=2026-12-10&gacha=2026-12-01", headers=h["bos"]), 400)
        t("2 yillik davr", await c.get("/hisobotlar/sotuv?dan=2024-01-01&gacha=2026-01-01", headers=h["bos"]), 400)

        print("--- Excel ---")
        r = t("bos: sotuv Excel", await c.get("/hisobotlar/sotuv/excel", headers=h["bos"]), 200)
        tekshir(f"fayl turi xlsx, nomi: {r.headers.get('content-disposition')}", "spreadsheetml" in r.headers["content-type"] and ".xlsx" in r.headers["content-disposition"])
        wb = xlsx(r)
        tekshir(f"varaqlar: {wb.sheetnames}", wb.sheetnames == ["Кунлик", "Мижозлар", "Моделлар"])
        xavfli = [c for row in wb["Мижозлар"].iter_rows() for c in row if isinstance(c.value, str) and "HYPERLINK" in c.value]
        tekshir(f"formula zararsizlantirildi: {xavfli[0].value[:20]!r}…, turi: {xavfli[0].data_type}", xavfli and xavfli[0].value.startswith("'=") and xavfli[0].data_type == "s")
        r = t("bos: ishlab chiqarish Excel", await c.get("/hisobotlar/ishlab-chiqarish/excel", headers=h["bos"]), 200)
        ws = xlsx(r)["Бўлимлар"]
        jami = [row for row in ws.iter_rows(values_only=True) if row and row[0] == "ЖАМИ"]
        tekshir(f"JAMI qatori: {jami[0] if jami else None}", jami and jami[0][1] >= 110)
        t("bos: mato Excel", await c.get("/hisobotlar/mato/excel", headers=h["bos"]), 200)
        await c.post("/ish-yozuvlari", json={**mah, "ishchi_id": I["tik"], "bolim_id": I["tikuv"], "soni": 10, "sana": "2020-04-03"}, headers=h["bos"])
        did = (await c.post("/oylik/davrlar", json={"boshlanish": "2020-04-01", "tugash": "2020-04-15"}, headers=h["bos"])).json()["id"]
        r = t("bos: oylik Excel", await c.get(f"/oylik/davrlar/{did}/excel", headers=h["bos"]), 200)
        qatorlar = list(xlsx(r)["Ойлик"].iter_rows(values_only=True))
        tikuvchi = next((q for q in qatorlar if q and q[0] == "Sinov tik"), None)
        tekshir(f"oylik qatori: {tikuvchi[:4] if tikuvchi else None}", tikuvchi and tikuvchi[2] == 10 and tikuvchi[3] == 20000)
        r = await c.get("/audit-jurnali?amal=eksport", headers=h["bos"])
        tekshir(f"4 ta Excel yuklash audit jurnalida: {[x['jadval'] for x in r.json()[:4]]}", len(r.json()) >= 4)


async def test_hisobotlar():
    try:
        await main()
    finally:
        await tozala()
        await engine.dispose()
    xulosa()
