"""Zaxira (backup): baza + rasmlar bitta .zip faylga.

    .venv\\Scripts\\python -m app.zaxira                 zaxira olish (har kuni avtomatik ishlaydi)
    .venv\\Scripts\\python -m app.zaxira tekshir         oxirgi zaxirani vaqtinchalik bazaga tiklab ko'rish
    .venv\\Scripts\\python -m app.zaxira royxat          mavjud zaxiralar
    .venv\\Scripts\\python -m app.zaxira tikla FAYL --tasdiqlayman
                                                      ASOSIY bazani zaxiradan tiklash (avval joriy holat zaxiralanadi)

Zaxira fayli `mini_boss_2026-12-02_2100.zip`:
    baza.sql        mysqldump (bitta tranzaksiya: ishlab turgan bazadan ham izchil nusxa), triggerlar bilan
    media/...       model, mato, xodim rasmlari
    malumot.json    sana, baza nomi, migratsiya versiyasi, jadvallardagi qatorlar soni

Xavfsizlik:
- Zaxira faqat o'qiy oladigan `mini_boss_zaxira` foydalanuvchisi bilan olinadi.
- Parol buyruq qatoriga yozilmaydi (boshqa dasturlar ko'rishi mumkin): vaqtinchalik sozlama fayli orqali beriladi.
- Fayl avval `.tmp` nomi bilan yoziladi, to'liq tayyor bo'lgach nomi o'zgaradi: yarim zaxira qolmaydi.
- Zaxirada parol hashlari va xodimlarning shaxsiy ma'lumotlari bor: faylni begonaga bermang.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import pymysql

from app.database.config import settings
from app.utils.security import TOSHKENT

PREFIKS = f"{settings.DB_NAME}_"
BOLAK = 1024 * 1024
TEKSHIR_BAZA = f"{settings.DB_NAME}_zaxira_tekshir"


class ZaxiraXato(Exception):
    pass


# ---------- Yordamchilar ----------

def _dastur(nom: str) -> str:
    """mysqldump / mysql faylini topadi."""
    exe = nom + (".exe" if os.name == "nt" else "")
    if settings.MYSQL_BIN_DIR:
        yol = Path(settings.MYSQL_BIN_DIR) / exe
        if yol.is_file():
            return str(yol)
    if topildi := shutil.which(nom):
        return topildi
    for naqsh in ("C:/Program Files/MySQL/MySQL Server */bin", "/usr/bin", "/usr/local/mysql/bin"):
        for papka in sorted(glob.glob(naqsh), reverse=True):
            if (Path(papka) / exe).is_file():
                return str(Path(papka) / exe)
    raise ZaxiraXato(f"'{nom}' topilmadi. .env da MYSQL_BIN_DIR ni ko'rsating.")


@contextmanager
def _sozlama_fayli(user: str, parol: str):
    """Parolni buyruq qatorisiz berish uchun vaqtinchalik [client] fayli (faqat egasi o'qiy oladi)."""
    fd, yol = tempfile.mkstemp(suffix=".cnf")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            parol_q = parol.replace("\\", "\\\\").replace('"', '\\"')
            f.write(f'[client]\nuser="{user}"\npassword="{parol_q}"\n'
                    f"host={settings.DB_HOST}\nport={settings.DB_PORT}\ndefault-character-set=utf8mb4\n")
        os.chmod(yol, 0o600)
        yield yol
    finally:
        os.unlink(yol)


def _ulan(user: str, parol: str, baza: str | None = None):
    return pymysql.connect(host=settings.DB_HOST, port=settings.DB_PORT, user=user, password=parol,
                           database=baza, charset="utf8mb4")


def _holat(user: str, parol: str, baza: str) -> dict:
    """Jadvallar, qatorlar soni, triggerlar, migratsiya versiyasi (izchil holatda)."""
    u = _ulan(user, parol, baza)
    try:
        with u.cursor() as c:
            c.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
            c.execute("SELECT table_name FROM information_schema.tables "
                      "WHERE table_schema = %s AND table_type = 'BASE TABLE' ORDER BY table_name", (baza,))
            jadvallar = [r[0] for r in c.fetchall()]
            soni = {}
            for j in jadvallar:
                c.execute(f"SELECT COUNT(*) FROM `{j}`")
                soni[j] = c.fetchone()[0]
            c.execute("SELECT trigger_name FROM information_schema.triggers WHERE trigger_schema = %s "
                      "ORDER BY trigger_name", (baza,))
            triggerlar = [r[0] for r in c.fetchall()]
            versiya = None
            if "alembic_version" in jadvallar:
                c.execute("SELECT version_num FROM alembic_version")
                versiya = (c.fetchone() or [None])[0]
            c.execute("COMMIT")
    finally:
        u.close()
    return {"qatorlar": soni, "triggerlar": triggerlar, "migratsiya": versiya}


def _hajm(b: int) -> str:
    return f"{b / BOLAK:.1f} MB" if b >= BOLAK else f"{b / 1024:.0f} KB"


def zaxiralar(papka: Path | None = None) -> list[Path]:
    """Eng yangisi oxirida."""
    papka = papka or Path(settings.ZAXIRA_DIR)
    return sorted(papka.glob(f"{PREFIKS}*.zip"), key=lambda p: p.stat().st_mtime)


# ---------- Zaxira olish ----------

def zaxira_ol() -> Path:
    papka = Path(settings.ZAXIRA_DIR)
    papka.mkdir(parents=True, exist_ok=True)
    nom = f"{PREFIKS}{datetime.now(TOSHKENT):%Y-%m-%d_%H%M%S}.zip"
    yakuniy = papka / nom
    tmp = papka / (nom + ".tmp")
    user, parol = settings.ZAXIRA_USER
    boshlandi = time.monotonic()

    try:
        holat = _holat(user, parol, settings.DB_NAME)
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            # 1) Baza: mysqldump chiqishi to'g'ridan-to'g'ri zip ichiga oqadi (vaqtinchalik katta fayl yo'q)
            with _sozlama_fayli(user, parol) as cnf, tempfile.TemporaryFile() as xato_f:
                buyruq = [_dastur("mysqldump"), f"--defaults-extra-file={cnf}",
                          "--single-transaction", "--quick", "--routines", "--triggers", "--events",
                          "--no-tablespaces", "--hex-blob", "--set-gtid-purged=OFF",
                          "--default-character-set=utf8mb4", settings.DB_NAME]
                p = subprocess.Popen(buyruq, stdout=subprocess.PIPE, stderr=xato_f)
                oxiri = b""
                with zf.open("baza.sql", "w", force_zip64=True) as sql:
                    while bolak := p.stdout.read(BOLAK):
                        sql.write(bolak)
                        oxiri = (oxiri + bolak)[-200:]
                kod = p.wait()
                xato_f.seek(0)
                xato_matn = xato_f.read().decode("utf-8", "replace").strip()
            if kod != 0:
                raise ZaxiraXato(f"mysqldump xato bilan tugadi ({kod}): {xato_matn[:500]}")
            if b"-- Dump completed" not in oxiri:
                raise ZaxiraXato("mysqldump chiqishi to'liq emas (oxirgi qator yo'q)")

            # 2) Rasmlar (webp allaqachon siqilgan: qayta siqilmaydi)
            media = Path(settings.MEDIA_DIR)
            rasm_soni = 0
            if media.is_dir():
                for f in sorted(media.rglob("*")):
                    if f.is_file():
                        zf.write(f, f"media/{f.relative_to(media).as_posix()}", compress_type=zipfile.ZIP_STORED)
                        rasm_soni += 1

            # 3) Ma'lumot
            zf.writestr("malumot.json", json.dumps({
                "vaqt": datetime.now(TOSHKENT).isoformat(timespec="seconds"),
                "baza": settings.DB_NAME,
                "fayllar": rasm_soni,
                **holat,
            }, ensure_ascii=False, indent=2))

        # Zip butunligini tekshirish
        with zipfile.ZipFile(tmp) as zf:
            if (buzuq := zf.testzip()) is not None:
                raise ZaxiraXato(f"zip ichida buzilgan fayl: {buzuq}")
        os.replace(tmp, yakuniy)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise

    jami = sum(holat["qatorlar"].values())
    print(f"Zaxira tayyor: {yakuniy}  ({_hajm(yakuniy.stat().st_size)}, {len(holat['qatorlar'])} jadval, "
          f"{jami} qator, {rasm_soni} fayl, {time.monotonic() - boshlandi:.1f} s)")

    if settings.ZAXIRA_NUSXA_DIR:
        nusxa = Path(settings.ZAXIRA_NUSXA_DIR)
        try:
            nusxa.mkdir(parents=True, exist_ok=True)
            shutil.copy2(yakuniy, nusxa / (nom + ".tmp"))
            os.replace(nusxa / (nom + ".tmp"), nusxa / nom)
            print(f"Nusxa: {nusxa / nom}")
            eskilarini_ochir(nusxa)
        except OSError as e:  # fleshka ulanmagan bo'lsa ham asosiy zaxira saqlanib qoladi
            print(f"OGOHLANTIRISH: ikkinchi joyga nusxa olinmadi: {e}", file=sys.stderr)

    eskilarini_ochir(papka)
    return yakuniy


def eskilarini_ochir(papka: Path, hozir: float | None = None) -> list[Path]:
    """ZAXIRA_SAQLASH_KUN dan eskilarini o'chiradi, lekin eng yangi ZAXIRA_KAMIDA tasi doim qoladi."""
    hozir = hozir or time.time()
    chegara = hozir - settings.ZAXIRA_SAQLASH_KUN * 86400
    hammasi = zaxiralar(papka)
    saqlanadi = set(hammasi[-settings.ZAXIRA_KAMIDA:]) if settings.ZAXIRA_KAMIDA > 0 else set()
    ochdi = []
    for f in hammasi:
        if f not in saqlanadi and f.stat().st_mtime < chegara:
            f.unlink()
            ochdi.append(f)
    for f in papka.glob(f"{PREFIKS}*.zip.tmp"):  # uzilib qolgan eski urinishlar
        if f.stat().st_mtime < hozir - 86400:
            f.unlink()
    if ochdi:
        print(f"Eski zaxiralar o'chirildi: {len(ochdi)} ta")
    return ochdi


# ---------- Tiklash ----------

def _bazaga_yukla(fayl: Path, baza: str) -> None:
    """Zaxiradagi baza.sql ni `baza` ga yuklaydi (migratsiya foydalanuvchisi bilan: CREATE/TRIGGER huquqi kerak)."""
    user, parol = settings.MIGRATSIYA_USER
    u = _ulan(user, parol)
    try:
        with u.cursor() as c:
            c.execute(f"CREATE DATABASE IF NOT EXISTS `{baza}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci")
    finally:
        u.close()
    with zipfile.ZipFile(fayl) as zf, zf.open("baza.sql") as sql, \
            _sozlama_fayli(user, parol) as cnf, tempfile.TemporaryFile() as xato_f:
        p = subprocess.Popen([_dastur("mysql"), f"--defaults-extra-file={cnf}", baza],
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=xato_f)
        try:
            while bolak := sql.read(BOLAK):
                p.stdin.write(bolak)
        except BrokenPipeError:
            pass  # mysql xato bilan to'xtadi: pastda xabari chiqadi
        finally:
            try:
                p.stdin.close()
            except BrokenPipeError:
                pass
        kod = p.wait()
        xato_f.seek(0)
        xato_matn = xato_f.read().decode("utf-8", "replace").strip()
    if kod != 0:
        raise ZaxiraXato(f"mysql xato bilan tugadi ({kod}): {xato_matn[:500]}")


def _malumot(fayl: Path) -> dict:
    with zipfile.ZipFile(fayl) as zf:
        return json.loads(zf.read("malumot.json"))


def tekshir(fayl: Path | None = None) -> bool:
    """Zaxirani vaqtinchalik bazaga tiklab, jadvallar/qatorlar/triggerlarni solishtiradi. Asosiy bazaga tegmaydi."""
    if fayl is None:
        if not (bor := zaxiralar()):
            raise ZaxiraXato("Zaxira yo'q")
        fayl = bor[-1]
    m = _malumot(fayl)
    print(f"Tekshirilmoqda: {fayl.name}  ({m['vaqt']})")
    user, parol = settings.MIGRATSIYA_USER

    def ochir_baza():
        u = _ulan(user, parol)
        try:
            with u.cursor() as c:
                c.execute(f"DROP DATABASE IF EXISTS `{TEKSHIR_BAZA}`")
        finally:
            u.close()

    ochir_baza()
    try:
        _bazaga_yukla(fayl, TEKSHIR_BAZA)
        h = _holat(user, parol, TEKSHIR_BAZA)
    finally:
        ochir_baza()

    xatolar = []
    if set(h["qatorlar"]) != set(m["qatorlar"]):
        xatolar.append(f"jadvallar farq qiladi: {sorted(set(m['qatorlar']) ^ set(h['qatorlar']))}")
    for j, n in m["qatorlar"].items():
        if h["qatorlar"].get(j) != n:
            xatolar.append(f"{j}: kutilgan {n}, tiklangan {h['qatorlar'].get(j)}")
    if h["triggerlar"] != m["triggerlar"]:
        xatolar.append(f"triggerlar farq qiladi: {m['triggerlar']} / {h['triggerlar']}")
    if h["migratsiya"] != m["migratsiya"]:
        xatolar.append(f"migratsiya versiyasi farq qiladi: {m['migratsiya']} / {h['migratsiya']}")
    with zipfile.ZipFile(fayl) as zf:
        fayllar = sum(1 for n in zf.namelist() if n.startswith("media/"))
    if fayllar != m["fayllar"]:
        xatolar.append(f"rasm fayllari: kutilgan {m['fayllar']}, zipda {fayllar}")

    if xatolar:
        print("ZAXIRA BUZUQ:")
        for x in xatolar:
            print("  -", x)
        return False
    print(f"OK: {len(h['qatorlar'])} jadval, {sum(h['qatorlar'].values())} qator, "
          f"{len(h['triggerlar'])} trigger, {fayllar} fayl to'liq tiklandi.")
    return True


def tikla(fayl: Path) -> None:
    """ASOSIY bazani va rasmlarni zaxiradan tiklaydi. Server (uvicorn) to'xtatilgan bo'lishi kerak."""
    m = _malumot(fayl)
    media = Path(settings.MEDIA_DIR).resolve()
    with zipfile.ZipFile(fayl) as zf:
        if "baza.sql" not in zf.namelist():
            raise ZaxiraXato("zip ichida baza.sql yo'q")
        nomlar = [n for n in zf.namelist() if n.startswith("media/") and not n.endswith("/")]
    for n in nomlar:  # hech narsa o'zgartirilishidan OLDIN tekshiriladi
        manzil = (media / n.removeprefix("media/")).resolve()
        if not manzil.is_relative_to(media):  # zip ichidagi "../" bilan tashqariga yozishdan himoya
            raise ZaxiraXato(f"xavfli fayl nomi: {n}")

    print(f"Tiklanmoqda: {fayl.name}  ({m['vaqt']}) -> baza '{settings.DB_NAME}'")
    print("Avval joriy holat zaxiralanadi (xato qilinsa, qaytarish uchun)...")
    zaxira_ol()

    _bazaga_yukla(fayl, settings.DB_NAME)

    with zipfile.ZipFile(fayl) as zf:
        if media.is_dir():
            shutil.rmtree(media)
        media.mkdir(parents=True)
        for n in nomlar:
            manzil = media / n.removeprefix("media/")
            manzil.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(n) as src, open(manzil, "wb") as dst:
                shutil.copyfileobj(src, dst)
    print(f"Tiklandi: baza va {len(nomlar)} fayl. Serverni qayta ishga tushiring.")
    print("Eslatma: zaxiradan keyin yaratilgan login sessiyalari yo'qoladi, foydalanuvchilar qayta kirishi mumkin.")


# ---------- Buyruq qatori ----------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.zaxira", description="Baza va rasmlar zaxirasi")
    sub = ap.add_subparsers(dest="amal")
    sub.add_parser("ol", help="zaxira olish (standart)")
    t = sub.add_parser("tekshir", help="zaxirani vaqtinchalik bazaga tiklab tekshirish")
    t.add_argument("fayl", nargs="?", type=Path)
    sub.add_parser("royxat", help="mavjud zaxiralar")
    k = sub.add_parser("tikla", help="ASOSIY bazani zaxiradan tiklash")
    k.add_argument("fayl", type=Path)
    k.add_argument("--tasdiqlayman", action="store_true", help="joriy ma'lumotlar zaxiradagisi bilan almashadi")
    a = ap.parse_args(argv)

    try:
        if a.amal in (None, "ol"):
            zaxira_ol()
        elif a.amal == "tekshir":
            return 0 if tekshir(a.fayl) else 1
        elif a.amal == "royxat":
            bor = zaxiralar()
            for f in bor:
                print(f"{f.name}  {_hajm(f.stat().st_size):>9}")
            print(f"Jami: {len(bor)} ta, papka: {settings.ZAXIRA_DIR}")
        elif a.amal == "tikla":
            if not a.tasdiqlayman:
                print("Bu amal ASOSIY bazadagi ma'lumotlarni zaxiradagisi bilan almashtiradi.\n"
                      "Rozi bo'lsangiz, --tasdiqlayman qo'shib qayta ishga tushiring.")
                return 2
            tikla(a.fayl)
    except ZaxiraXato as e:
        print(f"XATO: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
