"""Telegram bot: boshliqqa kunlik hisobot.

Ulanish (ID qo'lda yozilmaydi):
1. Boshliq botda /start bosadi → bot "📱 Raqamimni yuborish" tugmasini chiqaradi.
2. Telegram raqamni o'zi beradi (qo'lda yozib yoki birovnikini yuborib bo'lmaydi: contact.user_id == from.id).
3. Raqam bazadagi faol boshliq loginiga (telefon kaliti) mos kelsa — chat ulanadi.

Bot yengil: faqat ilovani ochish tugmasi va kunlik hisobot. Bazaga hech narsa yozmaydi (faqat o'qiydi):
ulangan chatlar TELEGRAM_LINKS_FILE (JSON) faylida saqlanadi.
Hisobot har kuni TELEGRAM_REPORT_HOUR:MINUTE da (Toshkent) cron orqali yuboriladi.
Bot: `python -m app.telegram_bot` (long polling, alohida jarayon).
"""
from __future__ import annotations

import html
import json
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import date

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings, today
from app.cyr import to_cyr
from app.deps import Period
from app.errors import AppError
from app.models import User
from app.phone import normalize

log = logging.getLogger("tikuv.telegram")
# httpx so'rov URL ini (unda bot tokeni bor) jurnalga yozmasin.
logging.getLogger("httpx").setLevel(logging.WARNING)

MONTHS = ["январ", "феврал", "март", "апрел", "май", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр"]
WEEKDAYS = ["Душанба", "Сешанба", "Чоршанба", "Пайшанба", "Жума", "Шанба", "Якшанба"]

CONTACT_KB = {
    "keyboard": [[{"text": "📱 Рақамимни юбориш", "request_contact": True}]],
    "resize_keyboard": True,
    "one_time_keyboard": True,
}
NO_KB = {"remove_keyboard": True}
APP_URL = "https://189-74-101-44.sslip.io/app/"
OPEN_TEXT = "Иловани очиш учун қуйидаги тугмани босинг 👇"
OPEN_KB = {"inline_keyboard": [[{"text": "📱 ИЛОВАНИ ОЧИШ", "web_app": {"url": APP_URL}}]]}


def _n(v: int) -> str:
    s = f"{abs(int(v)):,}".replace(",", " ")
    return f"-{s}" if v < 0 else s


def _som(v: int) -> str:
    return f"{_n(v)} сўм"


def _day(d: date) -> str:
    return f"{d.day}-{MONTHS[d.month - 1]} {d.year}, {WEEKDAYS[d.weekday()]}"


def build_report(db: Session, day: date) -> str:
    """Kunlik hisobot matni (HTML). Raqamlar /stats/overview bilan bir xil."""
    from app.routers.stats import overview  # aylanma importdan qochish

    data = overview(Period(from_=day, to=day), None, None, db)
    t = data["totals"]
    lines = [
        "📊 <b>КУНЛИК ҲИСОБОТ</b>",
        f"🗓 <b>{_day(day)}</b>",
        "",
        f"✂️ <b>Ишлаб чиқарилди: {_n(t['produced_qty'])} дона</b>",
        f"🛍 <b>Сотилди: {_n(t['sold_qty'])} дона</b> ({_n(t['sales_count'])} та сотув)",
        f"💰 <b>Тушум: {_som(t['revenue_uzs'])}</b>",
        f"🏷 <b>Сотилган маҳсулот таннархи: {_som(t['cost_of_goods_uzs'])}</b>",
        f"📈 <b>Соф фойда: {_som(t['net_profit_uzs'])}</b>",
        "",
        f"🧵 <b>Хомашё хариди: {_som(t['raw_purchase_uzs'])}</b>",
        f"🧾 <b>Харажатлар: {_som(t['expenses_uzs'])}</b>",
        f"👷 <b>Иш ҳақи (ҳисобланган): {_som(t['wages_uzs'])}</b>",
        f"💵 <b>Содда фойда: {_som(t['simple_profit_uzs'])}</b>",
    ]
    busy = [r for r in data["by_filial"]
            if any(r[k] for k in ("produced_qty", "sold_qty", "revenue_uzs", "raw_purchase_uzs", "expenses_uzs",
                                  "wages_uzs"))]
    if busy:
        lines += ["", "🏭 <b>ФИЛИАЛЛАР</b>"]
        for r in busy:
            lines.append(f"• <b>{html.escape(to_cyr(r['filial_name']))}</b>: {_n(r['produced_qty'])} дона ишлаб "
                         f"чиқарилди, {_n(r['sold_qty'])} дона сотилди, тушум {_som(r['revenue_uzs'])}")
    if not any(t[k] for k in ("produced_qty", "sold_qty", "raw_purchase_uzs", "expenses_uzs", "wages_uzs")):
        lines += ["", "<b>Бугун ҳеч нарса киритилмаган.</b>"]
    return "\n".join(lines)


@dataclass
class Reply:
    chat_id: int
    text: str
    markup: dict | None = field(default=None)


def _boss_by_phone(db: Session, raw: str) -> User | None:
    try:
        key = normalize(raw)
    except AppError:
        return None
    u = db.scalar(select(User).where(User.login == key))
    if u is None or not u.is_active or u.role != "boss":
        return None
    return u


def load_links() -> dict[int, int]:
    """chat_id -> user_id."""
    try:
        with open(settings.telegram_links_file, encoding="utf-8") as f:
            return {int(k): int(v) for k, v in json.load(f).items()}
    except FileNotFoundError:
        return {}
    except (ValueError, OSError):
        log.exception("Ulanishlar fayli o'qilmadi")
        return {}


def save_links(links: dict[int, int]) -> None:
    tmp = settings.telegram_links_file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({str(k): v for k, v in links.items()}, f)
    os.replace(tmp, settings.telegram_links_file)


def _active_boss(db: Session, user_id: int) -> bool:
    u = db.get(User, user_id)
    return u is not None and u.is_active and u.role == "boss"


def handle_update(db: Session, update: dict) -> list[Reply]:
    """Bitta Telegram update → javoblar. Tarmoqqa chiqmaydi (test qilish oson)."""
    msg = update.get("message")
    if not msg or msg.get("chat", {}).get("type") != "private":
        return []
    chat_id = msg["chat"]["id"]
    sender = msg.get("from") or {}
    contact = msg.get("contact")
    links = load_links()

    if contact:
        if contact.get("user_id") != sender.get("id"):
            return [Reply(chat_id, "<b>Фақат ўзингизнинг рақамингизни тугма орқали юборинг.</b>", CONTACT_KB)]
        user = _boss_by_phone(db, contact.get("phone_number", ""))
        if user is None:
            # Kimligini oshkor qilmaymiz: boshliq bo'lmasa ham shunchaki "tasdiqlandi".
            return [Reply(chat_id, "✅ <b>Рақам тасдиқланди.</b>", NO_KB),
                    Reply(chat_id, OPEN_TEXT, OPEN_KB)]
        links[chat_id] = user.id
        save_links(links)
        log.info("Telegram ulandi: user=%s chat=%s", user.id, chat_id)
        hh = f"{settings.telegram_report_hour:02d}:{settings.telegram_report_minute:02d}"
        return [Reply(chat_id, "✅ <b>Сиз админ бўлиб кирдингиз.</b>\n\nСизга ҳисоботлар кунига бир марта "
                               f"(соат <b>{hh}</b> да) боради.", NO_KB),
                Reply(chat_id, OPEN_TEXT, OPEN_KB)]

    if chat_id in links and _active_boss(db, links[chat_id]):
        hh = f"{settings.telegram_report_hour:02d}:{settings.telegram_report_minute:02d}"
        return [Reply(chat_id, f"<b>Сиз админсиз.</b> Ҳисобот кунига бир марта (соат <b>{hh}</b> да) келади."),
                Reply(chat_id, OPEN_TEXT, OPEN_KB)]
    return [Reply(chat_id, "<b>Ассалому алайкум!</b>", CONTACT_KB),
            Reply(chat_id, OPEN_TEXT, OPEN_KB)]


class BotApi:
    def __init__(self, token: str):
        self.base = f"https://api.telegram.org/bot{token}"
        self.http = httpx.Client(timeout=httpx.Timeout(10, read=40))

    def call(self, method: str, **payload) -> dict:
        r = self.http.post(f"{self.base}/{method}", json=payload)
        data = r.json()
        if not data.get("ok"):
            raise TelegramError(data.get("error_code", r.status_code), data.get("description", ""))
        return data["result"]

    def send(self, reply: Reply) -> None:
        payload = {"chat_id": reply.chat_id, "text": reply.text, "parse_mode": "HTML",
                   "disable_web_page_preview": True}
        if reply.markup is not None:
            payload["reply_markup"] = reply.markup
        self.call("sendMessage", **payload)


class TelegramError(Exception):
    def __init__(self, code: int, description: str):
        super().__init__(f"{code}: {description}")
        self.code = code


def send_daily(db: Session, api: BotApi, day: date | None = None) -> int:
    """Barcha ulangan boshliqlarga hisobot. Botni bloklagan yoki endi boshliq bo'lmaganlar ro'yxatdan chiqadi."""
    day = day or today()
    links = load_links()
    if not links:
        return 0
    text = build_report(db, day)
    sent = 0
    changed = False
    for chat_id, user_id in list(links.items()):
        if not _active_boss(db, user_id):
            del links[chat_id]
            changed = True
            continue
        try:
            api.send(Reply(chat_id, text))
            sent += 1
        except TelegramError as e:
            log.warning("Hisobot yuborilmadi chat=%s: %s", chat_id, e)
            if e.code == 403:  # bot bloklangan
                del links[chat_id]
                changed = True
        except httpx.HTTPError as e:
            log.warning("Hisobot yuborilmadi chat=%s: %s", chat_id, e)
    if changed:
        save_links(links)
    return sent


def run_bot() -> None:
    from app.db import SessionLocal

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not settings.telegram_bot_token:
        log.error("TELEGRAM_BOT_TOKEN berilmagan — bot ishlamaydi")
        return
    api = BotApi(settings.telegram_bot_token)
    api.call("deleteMyCommands")
    offset = 0
    last_reply: dict[int, float] = {}
    log.info("Bot ishga tushdi")
    while True:
        try:
            updates = api.call("getUpdates", offset=offset, timeout=30, allowed_updates=["message"])
        except (httpx.HTTPError, TelegramError, ValueError) as e:
            log.warning("getUpdates: %s", e)
            time.sleep(5)
            continue
        for u in updates:
            offset = u["update_id"] + 1
            chat = (u.get("message") or {}).get("chat", {}).get("id")
            # Spamdan himoya: bitta chatga 2 soniyada bir martadan ko'p javob yo'q.
            if chat is not None and time.monotonic() - last_reply.get(chat, 0) < 2:
                continue
            try:
                with SessionLocal() as db:
                    replies = handle_update(db, u)
                for r in replies:
                    api.send(r)
                if chat is not None and replies:
                    last_reply[chat] = time.monotonic()
            except Exception:
                log.exception("Update qayta ishlanmadi")
        if len(last_reply) > 5000:
            last_reply.clear()
