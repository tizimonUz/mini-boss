"""Rasm yuklash (mato va mahsulot/model rasmlari, har biriga bitta).

Xavfsizlik:
1. Hajm chegarasi o'qish paytida tekshiriladi (Content-Length sarlavhasiga ishonilmaydi).
2. Fayl turi kengaytmasi yoki Content-Type bo'yicha EMAS, Pillow faylning ichini o'qib aniqlaydi.
   Faqat JPEG, PNG, WEBP qabul qilinadi.
3. "Dekompressiya bombasi" (kichik fayl, lekin 50 000 × 50 000 piksel) rad etiladi.
4. Rasm har doim QAYTA CHIZILADI va WEBP qilib saqlanadi: ichidagi yashirin kod, EXIF (GPS joylashuv,
   telefon modeli) o'chib ketadi. Asl fayl hech qachon diskka yozilmaydi.
5. Fayl nomi tasodifiy: foydalanuvchi bergan nom ishlatilmaydi (path traversal bo'lmaydi).
6. Rasmlar ochiq papka sifatida berilmaydi: faqat kirgan foydalanuvchi /rasmlar/... orqali oladi.
"""
import re
import secrets
from io import BytesIO
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageOps

from app.database.config import settings

KATEGORIYALAR = {"modellar", "matolar", "xodimlar"}
_RUXSAT_TURLAR = {"JPEG", "PNG", "WEBP"}
_MAX_PIKSEL = 40_000_000  # ~ 6300 × 6300: telefon kamerasi uchun yetarli, bomba uchun yo'q
_NOM = re.compile(r"^[A-Za-z0-9_-]{16,40}(_kichik)?\.webp$")

PAPKA = Path(settings.MEDIA_DIR).resolve()


def _rad(xabar: str, kod: int = status.HTTP_400_BAD_REQUEST) -> HTTPException:
    return HTTPException(kod, xabar)


async def _oqi(fayl: UploadFile) -> bytes:
    chegara = settings.RASM_MAX_MB * 1024 * 1024
    qismlar, jami = [], 0
    while qism := await fayl.read(256 * 1024):
        jami += len(qism)
        if jami > chegara:
            raise _rad(f"Расм ҳажми {settings.RASM_MAX_MB} МБ дан ошмаслиги керак", status.HTTP_413_CONTENT_TOO_LARGE)
        qismlar.append(qism)
    if not jami:
        raise _rad("Файл бўш")
    return b"".join(qismlar)


def _qayta_chiz(xom: bytes) -> tuple[bytes, bytes]:
    """(katta, kichik) WEBP baytlari. Har qanday muammo → 400."""
    try:
        with Image.open(BytesIO(xom)) as im:
            if im.format not in _RUXSAT_TURLAR:
                raise _rad("Фақат JPG, PNG ёки WEBP расм юклаш мумкин")
            if im.width * im.height > _MAX_PIKSEL:
                raise _rad("Расм ўлчами жуда катта")
            im.load()  # to'liq o'qish: buzilgan fayl shu yerda aniqlanadi
            im = ImageOps.exif_transpose(im)  # telefonda burilgan rasm to'g'ri turadi
            im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB")

            def saqla(o: int) -> bytes:
                nusxa = im.copy()
                nusxa.thumbnail((o, o), Image.Resampling.LANCZOS)
                buf = BytesIO()
                nusxa.save(buf, "WEBP", quality=82, method=4)  # EXIF yozilmaydi
                return buf.getvalue()

            return saqla(settings.RASM_MAX_TOMON), saqla(settings.RASM_KICHIK_TOMON)
    except HTTPException:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise _rad("Расм ўлчами жуда катта")
    except Exception:
        raise _rad("Файл расм эмас ёки бузилган")


async def rasm_saqla(fayl: UploadFile, kategoriya: str) -> str:
    """Rasmni tekshiradi, qayta chizadi, diskka yozadi. Bazaga yoziladigan kalitni qaytaradi: "modellar/<nom>"."""
    assert kategoriya in KATEGORIYALAR
    xom = await _oqi(fayl)
    katta, kichik = await run_in_threadpool(_qayta_chiz, xom)  # Pillow sekin: serverni bloklamasin
    nom = secrets.token_urlsafe(18)
    papka = PAPKA / kategoriya
    papka.mkdir(parents=True, exist_ok=True)
    (papka / f"{nom}.webp").write_bytes(katta)
    (papka / f"{nom}_kichik.webp").write_bytes(kichik)
    return f"{kategoriya}/{nom}"


def rasm_ochir(kalit: str | None) -> None:
    """Diskdan o'chirish. Bazadagi o'zgarish commit bo'lgandan KEYIN chaqiriladi."""
    if not kalit:
        return
    kategoriya, _, nom = kalit.partition("/")
    if kategoriya not in KATEGORIYALAR or not nom:
        return
    for oxiri in (".webp", "_kichik.webp"):
        (PAPKA / kategoriya / f"{nom}{oxiri}").unlink(missing_ok=True)



def fayl_yoli(kategoriya: str, nom: str) -> Path:
    """GET /rasmlar/... uchun: faqat to'g'ri nomli, media papkasi ichidagi fayl. Aks holda 404."""
    if kategoriya not in KATEGORIYALAR or not _NOM.match(nom):
        raise _rad("Расм топилмади", status.HTTP_404_NOT_FOUND)
    yol = (PAPKA / kategoriya / nom).resolve()
    if PAPKA not in yol.parents or not yol.is_file():
        raise _rad("Расм топилмади", status.HTTP_404_NOT_FOUND)
    return yol
