"""O'zbekiston telefon raqami: kiritish har xil bo'lishi mumkin, saqlash bir xil.

"90 000 00 00", "900000000", "+998 90 000-00-00", "998900000000" → kalit: "998900000000",
ko'rinishi: "+998 90 000 00 00".
"""
import re

from app.errors import validation


def normalize(raw: str, field: str = "phone") -> str:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 9:
        digits = "998" + digits
    if len(digits) != 12 or not digits.startswith("998"):
        raise validation(f"{field}: telefon raqami noto'g'ri (masalan 90 123 45 67)", {"field": field})
    return digits


def pretty(key: str) -> str:
    d = key
    return f"+{d[:3]} {d[3:5]} {d[5:8]} {d[8:10]} {d[10:12]}"


def clean(raw: str | None, field: str = "phone") -> str | None:
    """Ixtiyoriy raqam (hodim, mijoz): bo'sh bo'lsa None, aks holda chiroyli ko'rinishda."""
    if raw is None or not raw.strip():
        return None
    return pretty(normalize(raw, field))
