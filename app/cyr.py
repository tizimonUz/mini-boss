"""Lotin → kirill (desktop tikuv/i18n.py bilan bir xil qoidalar). Telegram bot matnlari uchun."""
import re

_APOS = "'ʻʼ’`‘"
_DIGRAPH = {"sh": "ш", "ch": "ч", "yo": "ё", "yu": "ю", "ya": "я", "ye": "е"}
_SINGLE = {"a": "а", "b": "б", "d": "д", "e": "е", "f": "ф", "g": "г", "h": "ҳ", "i": "и", "j": "ж", "k": "к",
           "l": "л", "m": "м", "n": "н", "o": "о", "p": "п", "q": "қ", "r": "р", "s": "с", "t": "т", "u": "у",
           "v": "в", "x": "х", "y": "й", "z": "з", "c": "с", "w": "в"}
_VOWELS = set("aeiou")
_WORD = re.compile(r"[A-Za-z" + _APOS + r"]+")
_SKIP = re.compile(r"https?://|www\.|@|\.svg|\.png|\.jpg|\.ico")
# so'zlar o'zgarmasin: o'lchov/kodlar
_KEEP = {"USD", "UZS", "API", "DTF", "PDF", "ID", "OK", "F5"}
_WORDS = {"manager": "менежер", "menejer": "менежер", "server": "сервер", "sotuvchi": "сотувчи"}


def _cap(src: str, dst: str) -> str:
    if src.isupper() and len(src) > 1:
        return dst.upper()
    if src[:1].isupper():
        return dst[:1].upper() + dst[1:]
    return dst


def _word(w: str) -> str:
    if w in _KEEP:
        return w
    low = w.lower()
    if low in _WORDS:
        return _cap(w, _WORDS[low])
    out = []
    i = 0
    n = len(low)
    while i < n:
        ch = low[i]
        nxt = low[i + 1] if i + 1 < n else ""
        src = w[i:i + 2]
        # o' g'
        if ch in "og" and nxt and nxt in _APOS:
            out.append(_cap(w[i], "ў" if ch == "o" else "ғ"))
            i += 2
            continue
        if ch in _APOS:
            out.append("ъ")
            i += 1
            continue
        pair = low[i:i + 2]
        if pair in _DIGRAPH and not (pair == "ye" and i > 0 and low[i - 1] not in _VOWELS):
            out.append(_cap(src, _DIGRAPH[pair]))
            i += 2
            continue
        if ch == "e":
            first = i == 0 or not low[i - 1].isalpha()
            out.append(_cap(w[i], "э" if first or (i > 0 and low[i - 1] in _VOWELS) else "е"))
            i += 1
            continue
        out.append(_cap(w[i], _SINGLE.get(ch, ch)))
        i += 1
    return "".join(out)


def to_cyr(text: str) -> str:
    if not text or _SKIP.search(text):
        return text
    parts = re.split(r"(\s+)", text)
    res = []
    for p in parts:
        # raqamli tokenlar (P1-00001, 12,5kg emas) o'zgarmaydi
        if re.search(r"[A-Za-z]\d", p):  # P1-00005, E2E kabi kodlar
            res.append(p)
            continue
        res.append(_WORD.sub(lambda m: _word(m.group(0)), p))
    return "".join(res)


