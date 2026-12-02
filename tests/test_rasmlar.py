"""Rasm yuklash sinovi (xavfsizlik hujumlari bilan). Barcha sinov ma'lumotlari va fayllari oxirida o'chiriladi."""
import asyncio
import os
from io import BytesIO

import httpx
from PIL import Image
from sqlalchemy import delete, select

from app.database import SessionLocal, engine
from app.main import app
from app.models import AuditJurnali, Foydalanuvchi, Mato, Model
from app.models.enums import Rol
from app.services.rasm import PAPKA, rasm_ochir
from app.utils.deps import kirish_limiti
from app.utils.security import parol_hash

from tests.yordamchi import t, tekshir, xulosa

P = "sinov_parol_123"
TEL = {"bos": "+998000000081", "admin": "+998000000082", "sot": "+998000000083", "tik": "+998000000084"}


def rasm_bayt(fmt="JPEG", olcham=(3000, 2000), rejim="RGB", exif=False, rang=(200, 30, 30)) -> bytes:
    im = Image.new(rejim, olcham, rang if rejim != "1" else 0)
    buf = BytesIO()
    kw = {}
    if exif:
        e = Image.Exif()
        e[0x010F] = "SinovKameraMaxfiy"   # Make
        e[0x0110] = "SinovTelefonModel"   # Model
        kw["exif"] = e.tobytes()
    im.save(buf, fmt, **kw)
    return buf.getvalue()


def disk(kalit_url: str | None) -> bool:
    if not kalit_url:
        return False
    return (PAPKA / kalit_url.removeprefix("/rasmlar/")).is_file()


async def tozala():
    async with SessionLocal() as db:
        for j in (Model, Mato):
            for (r,) in await db.execute(select(j.rasm).where(j.nomi.like("Sinov%"))):
                rasm_ochir(r)
            await db.execute(delete(j).where(j.nomi.like("Sinov%")))
        await db.execute(delete(Foydalanuvchi).where(Foydalanuvchi.telefon.like("+998000000%")))
        await db.commit()


async def main():
    await tozala()
    async with SessionLocal() as db:
        m, m2, mato = Model(nomi="Sinov Futbolka"), Model(nomi="Sinov Bosh model"), Mato(nomi="Sinov Kulirka")
        db.add_all([m, m2, mato])
        for k, rol in {"bos": Rol.bos, "admin": Rol.boshqaruvchi, "sot": Rol.sotuvchi, "tik": Rol.tikuvchi}.items():
            db.add(Foydalanuvchi(fio=f"Sinov {k}", telefon=TEL[k], parol_hash=parol_hash(P), rol=rol))
        await db.commit()
        I = {"m": m.id, "m2": m2.id, "mato": mato.id}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        h = {}
        for k in TEL:
            if k.startswith("tik"):
                continue  # tikuvchi ilovaga kirmaydi
            kirish_limiti._urinishlar.clear()
            r = await c.post("/auth/kirish", json={"telefon": TEL[k], "parol": P})
            h[k] = {"Authorization": f"Bearer {r.json()['access_token']}"}

        def fayl(b: bytes, nom="rasm.jpg", tur="image/jpeg"):
            return {"fayl": (nom, b, tur)}

        print("--- To'g'ri yuklash ---")
        jpg = rasm_bayt(exif=True)
        r = t("bos: model rasmi (3000×2000 JPEG, EXIF bilan)", await c.put(f"/modellar/{I['m']}/rasm", files=fayl(jpg), headers=h["bos"]), 200)
        j = r.json()
        tekshir(f"javobda URL bor, ichki kalit yo'q: {j.get('rasm_url')}", j["rasm_url"] and j["rasm_kichik_url"] and "rasm" not in j)
        r = t("sotuvchi: rasmni ko'rish", await c.get(j["rasm_url"], headers=h["sot"]), 200)
        katta = Image.open(BytesIO(r.content))
        tekshir(f"WEBP ga o'girildi, {katta.size} (eng uzun tomoni 1600)", katta.format == "WEBP" and max(katta.size) == 1600)
        tekshir("EXIF (kamera, telefon modeli) o'chirildi", len(katta.getexif()) == 0 and b"SinovKamera" not in r.content)
        tekshir(f"jpg {len(jpg)//1024} KB → webp {len(r.content)//1024} KB", len(r.content) < len(jpg))
        r = await c.get(j["rasm_kichik_url"], headers=h["sot"])
        tekshir(f"kichik nusxa: {Image.open(BytesIO(r.content)).size}", max(Image.open(BytesIO(r.content)).size) == 400)
        tekshir(f"kesh sarlavhasi: {r.headers.get('cache-control')}", "private" in r.headers.get("cache-control", ""))
        r = t("admin: mato rasmi (PNG, shaffof)", await c.put(f"/matolar/{I['mato']}/rasm", files=fayl(rasm_bayt("PNG", (500, 500), "RGBA", rang=(0, 0, 255, 100)), "m.png", "image/png"), headers=h["admin"]), 200)
        r = t("ma'lumotnomalarda rasm URL", await c.get("/malumotnomalar", headers=h["sot"]), 200)
        mm = next(x for x in r.json()["modellar"] if x["id"] == I["m"])
        tekshir("sotuvchi model rasmini ko'radi", mm["rasm_url"] == j["rasm_url"])

        print("--- Ruxsatlar ---")
        t("admin: model rasmi", await c.put(f"/modellar/{I['m']}/rasm", files=fayl(jpg), headers=h["admin"]), 403)
        t("sotuvchi: model rasmi", await c.put(f"/modellar/{I['m']}/rasm", files=fayl(jpg), headers=h["sot"]), 403)
        t("sotuvchi: mato rasmi", await c.put(f"/matolar/{I['mato']}/rasm", files=fayl(jpg), headers=h["sot"]), 403)
        t("tokensiz rasmni ko'rish", await c.get(j["rasm_url"]), 401)

        print("--- Hujumlar ---")
        t("matn fayli .jpg nomi bilan", await c.put(f"/modellar/{I['m2']}/rasm", files=fayl(b"bu rasm emas, <?php system($_GET['x']); ?>"), headers=h["bos"]), 400)
        t("GIF (ruxsat yo'q)", await c.put(f"/modellar/{I['m2']}/rasm", files=fayl(rasm_bayt("GIF", (10, 10), "P"), "a.gif", "image/gif"), headers=h["bos"]), 400)
        t("6 MB fayl", await c.put(f"/modellar/{I['m2']}/rasm", files=fayl(os.urandom(6 * 1024 * 1024)), headers=h["bos"]), 413)
        bomba = rasm_bayt("PNG", (9000, 9000), "1")
        t(f"dekompressiya bombasi ({len(bomba)//1024} KB fayl, 81 mln piksel)", await c.put(f"/modellar/{I['m2']}/rasm", files=fayl(bomba, "b.png", "image/png"), headers=h["bos"]), 400)
        t("buzilgan JPEG (yarmi kesilgan)", await c.put(f"/modellar/{I['m2']}/rasm", files=fayl(jpg[: len(jpg) // 2]), headers=h["bos"]), 400)
        t("bo'sh fayl", await c.put(f"/modellar/{I['m2']}/rasm", files=fayl(b""), headers=h["bos"]), 400)
        r = t("rasm + ichiga yashirilgan skript", await c.put(f"/modellar/{I['m2']}/rasm", files=fayl(rasm_bayt(olcham=(50, 50)) + b"<script>alert(1)</script>"), headers=h["bos"]), 200)
        tekshir("skript saqlangan faylga tushmadi", b"<script>" not in (await c.get(r.json()["rasm_url"], headers=h["bos"])).content)
        for yol in ["/rasmlar/modellar/..%2F..%2F.env", "/rasmlar/modellar/....%2F.env", "/rasmlar/boshqa/abcdefghijklmnopqrst.webp",
                    "/rasmlar/modellar/abcdefghijklmnopqrstuvwx.webp", "/rasmlar/modellar/%2E%2E%5C%2E%2E%5C.env"]:
            t(f"yo'l bo'ylab chiqish: {yol}", await c.get(yol, headers=h["bos"]), 404)

        print("--- Almashtirish va o'chirish ---")
        eski = j["rasm_url"]
        r = t("bos: model rasmini almashtirish", await c.put(f"/modellar/{I['m']}/rasm", files=fayl(rasm_bayt(olcham=(800, 800))), headers=h["bos"]), 200)
        tekshir("eski fayl diskdan o'chdi, yangisi bor", not disk(eski) and disk(r.json()["rasm_url"]))
        yangi = r.json()["rasm_url"]
        t("bos: model rasmini o'chirish", await c.delete(f"/modellar/{I['m']}/rasm", headers=h["bos"]), 204)
        r = await c.get("/modellar", headers=h["bos"])
        tekshir("fayllar diskdan o'chdi, URL bo'sh", not disk(yangi) and next(x for x in r.json() if x["id"] == I["m"])["rasm_url"] is None)
        t("rasmi yo'q modeldan o'chirish", await c.delete(f"/modellar/{I['m']}/rasm", headers=h["bos"]), 404)
        r = await c.get("/modellar", headers=h["bos"])
        m2_url = next(x for x in r.json() if x["id"] == I["m2"])["rasm_url"]
        t("bos: modelni butunlay o'chirish", await c.delete(f"/modellar/{I['m2']}", headers=h["bos"]), 204)
        tekshir("model bilan birga rasm fayli ham o'chdi", not disk(m2_url))
        async with SessionLocal() as db:
            a = (await db.execute(select(AuditJurnali).where(AuditJurnali.jadval == "modellar", AuditJurnali.yozuv_id == I["m"]))).scalars().all()
        tekshir(f"rasm o'zgarishlari audit jurnalida: {len(a)} ta", len(a) >= 3)


async def test_rasmlar():
    try:
        await main()
    finally:
        await tozala()
        await engine.dispose()
    xulosa()
