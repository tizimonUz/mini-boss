"""Zaxira: olish, tiklab tekshirish, buzuq zaxirani aniqlash, eskilarini o'chirish, tiklash. Faqat mini_boss_test bazasida."""
import json
import os
import time
import zipfile
from pathlib import Path

import pymysql

from app import zaxira
from app.database.config import settings

from tests.yordamchi import tekshir, xulosa

NOM = "Sinov Zaxira modeli"


def _sql(so_rov: str, *args):
    user, parol = settings.MIGRATSIYA_USER
    u = pymysql.connect(host=settings.DB_HOST, port=settings.DB_PORT, user=user, password=parol,
                        database=settings.DB_NAME, charset="utf8mb4", autocommit=True)
    try:
        with u.cursor() as c:
            c.execute(so_rov, args)
            return c.fetchall()
    finally:
        u.close()


def test_zaxira(tmp_path: Path, monkeypatch):
    assert settings.DB_NAME.endswith("_test"), "faqat sinov bazasida!"
    monkeypatch.setattr(settings, "ZAXIRA_DIR", str(tmp_path / "zaxira"))
    monkeypatch.setattr(settings, "ZAXIRA_NUSXA_DIR", str(tmp_path / "nusxa"))
    media = Path(settings.MEDIA_DIR)
    (media / "modellar").mkdir(parents=True, exist_ok=True)
    rasm = media / "modellar" / "sinovzaxirarasmi0000000.webp"
    rasm.write_bytes(b"RIFF....WEBPsinov")

    _sql("DELETE FROM modellar WHERE nomi = %s", NOM)
    _sql("INSERT INTO modellar (nomi) VALUES (%s)", NOM)
    try:
        print("--- Zaxira olish ---")
        f = zaxira.zaxira_ol()
        tekshir(f"fayl yaratildi: {f.name}", f.is_file() and f.parent == tmp_path / "zaxira")
        tekshir("ikkinchi joyga nusxa", (tmp_path / "nusxa" / f.name).is_file())
        tekshir("yarim (.tmp) fayl qolmadi", not list((tmp_path / "zaxira").glob("*.tmp")))
        with zipfile.ZipFile(f) as zf:
            nomlar = zf.namelist()
            sql = zf.read("baza.sql").decode("utf-8")
            m = json.loads(zf.read("malumot.json"))
        tekshir("zip ichida baza.sql, malumot.json, rasm", {"baza.sql", "malumot.json", "media/modellar/" + rasm.name} <= set(nomlar))
        tekshir("modellar ma'lumoti dumpda", NOM in sql)
        tekshir("audit qulfi triggerlari dumpda", "CREATE" in sql and "TRIGGER" in sql and len(m["triggerlar"]) == 2)
        tekshir("parol dumpda ham, zipda ham ochiq yozilmagan", settings.ZAXIRA_DB_PASSWORD not in sql if settings.ZAXIRA_DB_PASSWORD else True)
        tekshir(f"migratsiya versiyasi yozilgan: {m['migratsiya']}", bool(m["migratsiya"]))

        print("--- Tiklab tekshirish ---")
        tekshir("butun zaxira tiklanadi", zaxira.tekshir(f) is True)
        u, p = settings.MIGRATSIYA_USER
        qolgan = _sql("SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name = %s", zaxira.TEKSHIR_BAZA)
        tekshir("vaqtinchalik baza o'chirildi", qolgan[0][0] == 0)

        print("--- Buzuq zaxira aniqlanadi ---")
        buzuq = tmp_path / "buzuq.zip"
        with zipfile.ZipFile(f) as zin, zipfile.ZipFile(buzuq, "w") as zout:
            for n in zin.namelist():
                d = zin.read(n)
                if n == "baza.sql":
                    d = d.replace(NOM.encode(), b"X").replace(b"INSERT INTO `modellar`", b"-- INSERT INTO `modellar`")
                zout.writestr(n, d)
        tekshir("yo'qolgan qatorlar sezildi", zaxira.tekshir(buzuq) is False)

        print("--- Eskilarini o'chirish ---")
        papka = tmp_path / "eski"
        papka.mkdir()
        hozir = time.time()
        for i in range(6):
            z = papka / f"{zaxira.PREFIKS}2026-01-0{i + 1}_000000.zip"
            z.write_bytes(b"x")
            os.utime(z, (hozir - (30 - i) * 86400,) * 2)  # hammasi 25+ kun eski
        yangi = papka / f"{zaxira.PREFIKS}2026-12-01_000000.zip"
        yangi.write_bytes(b"x")
        ochdi = zaxira.eskilarini_ochir(papka, hozir)
        qoldi = [x.name for x in zaxira.zaxiralar(papka)]
        tekshir(f"eski o'chdi, eng yangi {settings.ZAXIRA_KAMIDA} tasi qoldi: {qoldi}",
                len(ochdi) == 7 - settings.ZAXIRA_KAMIDA and len(qoldi) == settings.ZAXIRA_KAMIDA and yangi.name in qoldi)

        print("--- Tiklash ---")
        tekshir("tasdiqsiz tiklash ishlamaydi", zaxira.main(["tikla", str(f)]) == 2)
        _sql("DELETE FROM modellar WHERE nomi = %s", NOM)
        rasm.unlink()
        oldin = len(zaxira.zaxiralar())
        tekshir("tasdiq bilan tiklash", zaxira.main(["tikla", str(f), "--tasdiqlayman"]) == 0)
        tekshir("o'chirilgan model qaytdi", _sql("SELECT COUNT(*) FROM modellar WHERE nomi = %s", NOM)[0][0] == 1)
        tekshir("o'chirilgan rasm qaytdi", rasm.is_file())
        tekshir("tiklashdan oldin joriy holat zaxiralandi", len(zaxira.zaxiralar()) == oldin + 1)
        try:
            _sql("DELETE FROM audit_jurnali LIMIT 1")
            qulf = False
        except pymysql.MySQLError:
            qulf = True
        tekshir("tiklangandan keyin ham audit jurnali qulflangan", qulf)

        print("--- Xavfli zip ---")
        yomon = tmp_path / "yomon.zip"
        with zipfile.ZipFile(f) as zin, zipfile.ZipFile(yomon, "w") as zout:
            for n in zin.namelist():
                zout.writestr(n, zin.read(n))
            zout.writestr("media/../../tashqariga.txt", b"hujum")
        oldin = len(zaxira.zaxiralar())
        tekshir("'../' bilan tashqariga yozish rad etildi", zaxira.main(["tikla", str(yomon), "--tasdiqlayman"]) == 1)
        tekshir("rad etilganda hech narsa boshlanmadi (yangi zaxira ham olinmadi)", len(zaxira.zaxiralar()) == oldin)
        tekshir("tashqarida fayl paydo bo'lmadi", not (media.parent / "tashqariga.txt").exists())
    finally:
        _sql("DELETE FROM modellar WHERE nomi = %s", NOM)
        rasm.unlink(missing_ok=True)
    xulosa()
