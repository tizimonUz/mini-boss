"""Testlar uchun yordamchi: tekshiruvlarni yig'adi, oxirida bittasi ham buzilgan bo'lsa test yiqiladi.

Har bir test ssenariy ko'rinishida yozilgan (yaratish → o'zgartirish → o'chirish...). Birinchi xatoda to'xtab qolmaslik
uchun `t()` va `tekshir()` xatoni yozib boradi, `xulosa()` esa oxirida barcha buzilgan tekshiruvlarni ko'rsatadi.
`pytest -s` bilan ishga tushirilsa, har bir tekshiruv ekranga chiqadi.
"""
_XATOLAR: list[str] = []
_OK = 0


def boshla() -> None:
    global _OK
    _XATOLAR.clear()
    _OK = 0


def t(nom: str, r, kutilgan: int):
    """HTTP javob kodi kutilgan kodga tengmi."""
    global _OK
    yaxshi = r.status_code == kutilgan
    izoh = ""
    if not yaxshi and "json" in r.headers.get("content-type", ""):
        izoh = r.text[:160]
    if yaxshi:
        _OK += 1
    else:
        _XATOLAR.append(f"{nom}: {r.status_code} (kutilgan {kutilgan}) {izoh}")
    print(f"[{'OK  ' if yaxshi else 'XATO'}] {nom}: {r.status_code} (kutilgan {kutilgan})")
    return r


def tekshir(nom: str, shart) -> None:
    global _OK
    if shart:
        _OK += 1
    else:
        _XATOLAR.append(nom)
    print(f"[{'OK  ' if shart else 'XATO'}] {nom}")


def xulosa() -> None:
    print(f"\n{_OK} OK, {len(_XATOLAR)} XATO")
    assert not _XATOLAR, f"{len(_XATOLAR)} ta tekshiruv buzildi:\n  - " + "\n  - ".join(_XATOLAR)
