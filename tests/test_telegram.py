"""Telegram bot: raqam orqali boshliqni ulash va kunlik hisobot (tarmoqqa chiqmaydi, bazaga yozmaydi)."""
import json

import pytest

from app.config import settings, today
from app.db import SessionLocal
from app.telegram import Reply, TelegramError, build_report, handle_update, load_links, send_daily


@pytest.fixture(autouse=True)
def links_file(tmp_path, monkeypatch):
    f = tmp_path / "links.json"
    monkeypatch.setattr(settings, "telegram_links_file", str(f))
    return f


def upd(chat=111, sender=111, text=None, contact=None, chat_type="private"):
    m = {"chat": {"id": chat, "type": chat_type}, "from": {"id": sender}}
    if text is not None:
        m["text"] = text
    if contact is not None:
        m["contact"] = contact
    return {"update_id": 1, "message": m}


def run(u):
    with SessionLocal() as db:
        return handle_update(db, u)


def test_start_asks_for_contact():
    r = run(upd(text="/start"))
    assert len(r) == 2 and r[0].markup["keyboard"][0][0]["request_contact"] is True
    assert r[1].markup["inline_keyboard"][0][0]["web_app"]["url"].endswith("/app/")


def test_boss_links_by_own_contact(links_file):
    r = run(upd(contact={"user_id": 111, "phone_number": "+998900000000"}))
    assert "админ бўлиб кирдингиз" in r[0].text
    assert json.loads(links_file.read_text())  # faylga yozildi
    assert list(load_links().keys()) == [111]
    # qayta /start — ulangan deb javob
    assert "Сиз админсиз" in run(upd(text="/start"))[0].text


def test_foreign_contact_rejected():
    r = run(upd(contact={"user_id": 999, "phone_number": "998900000000"}))
    assert "ўзингизнинг" in r[0].text and load_links() == {}


def test_non_boss_rejected(staff):
    r = run(upd(contact={"user_id": 111, "phone_number": "998900000005"}))  # sotuvchi
    assert "Рақам тасдиқланди" in r[0].text and load_links() == {}


def test_groups_ignored():
    assert run(upd(text="/start", chat_type="group")) == []


class FakeApi:
    def __init__(self, fail_code=None):
        self.sent: list[Reply] = []
        self.fail_code = fail_code

    def send(self, reply):
        if self.fail_code:
            raise TelegramError(self.fail_code, "x")
        self.sent.append(reply)


def test_daily_report_sent_to_linked_boss():
    run(upd(chat=222, sender=222, contact={"user_id": 222, "phone_number": "998900000000"}))
    api = FakeApi()
    with SessionLocal() as db:
        assert send_daily(db, api) == 1
        text = build_report(db, today())
    assert api.sent[0].chat_id == 222 and "КУНЛИК ҲИСОБОТ" in api.sent[0].text
    assert "Тушум" in text and "сўм" in text


def test_blocked_bot_unlinks():
    run(upd(chat=333, sender=333, contact={"user_id": 333, "phone_number": "998900000000"}))
    with SessionLocal() as db:
        assert send_daily(db, FakeApi(fail_code=403)) == 0
    assert load_links() == {}
