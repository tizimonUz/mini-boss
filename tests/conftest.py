"""Testlar faqat TEST_DB_NAME bazasida ishlaydi (asosiy bazaga tegmaydi)."""
import os
import uuid
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from dotenv import dotenv_values

_ROOT = Path(__file__).resolve().parents[1]
_env = dotenv_values(_ROOT / ".env")
_test_db = os.environ.get("TEST_DB_NAME") or _env.get("TEST_DB_NAME")
assert _test_db and _test_db.endswith("_test"), "TEST_DB_NAME '_test' bilan tugashi shart"
os.environ["DB_NAME"] = _test_db
os.environ["MEDIA_DIR"] = str(_ROOT / ".pytest_media")
os.environ["LOG_DIR"] = str(_ROOT / ".pytest_logs")
os.environ["BCRYPT_ROUNDS"] = "4"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import currency  # noqa: E402
from app.config import today  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402

assert engine.url.database == _test_db, "Testlar asosiy bazaga ulanmoqda!"

BOSS_PASSWORD = "BossParol123"
RATE = Decimal("12172.12")


@pytest.fixture(scope="session", autouse=True)
def _schema():
    # Test bazasidagi BARCHA jadvallar (eski sxemadan qolganlari ham) o'chiriladi, keyin qayta yaratiladi.
    with engine.begin() as conn:
        conn.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for (t,) in conn.execute(text("SELECT table_name FROM information_schema.tables "
                                      "WHERE table_schema = DATABASE()")).all():
            conn.execute(text(f"DROP TABLE `{t}`"))
        conn.execute(text("SET FOREIGN_KEY_CHECKS=1"))
    Base.metadata.create_all(engine)
    yield


@pytest.fixture(autouse=True)
def _clean_db(_schema):
    with engine.begin() as conn:
        conn.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        for t in reversed(Base.metadata.sorted_tables):
            conn.execute(text(f"DELETE FROM `{t.name}`"))
        conn.execute(text("SET FOREIGN_KEY_CHECKS=1"))
    with SessionLocal() as db:
        seed(db, "90 000 00 00", BOSS_PASSWORD)
    yield


class FakeCbu:
    """Markaziy bank o'rniga. rates: sana -> kurs; weekend: dam olish kunida oldingi juma kursi."""

    def __init__(self):
        self.down = False
        self.calls: list[date | None] = []
        self.rates: dict[date, Decimal] = {}

    def __call__(self, d: date | None = None):
        self.calls.append(d)
        if self.down:
            raise currency.CbuError("ulanib bo'lmadi")
        d = d or today()
        eff = d
        while eff.weekday() >= 5:
            eff -= timedelta(days=1)
        return eff, self.rates.get(eff, RATE)


@pytest.fixture(autouse=True)
def cbu(monkeypatch):
    fake = FakeCbu()
    monkeypatch.setattr(currency, "fetch_cbu", fake)
    return fake


class Api:
    def __init__(self, client: TestClient, token: str | None = None, user: dict | None = None):
        self.c = client
        self.token = token
        self.user = user or {}

    def _h(self, extra=None):
        h = {}
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        if extra:
            h.update(extra)
        return h

    def get(self, path, **params):
        return self.c.get(f"/api/v1{path}", params=params or None, headers=self._h())

    def post(self, path, json=None, key: str | None = None, **kw):
        return self.c.post(f"/api/v1{path}", json=json, headers=self._h({"Idempotency-Key": key or str(uuid.uuid4())}),
                           **kw)

    def patch(self, path, json=None):
        return self.c.patch(f"/api/v1{path}", json=json, headers=self._h())

    def put(self, path, json=None):
        return self.c.put(f"/api/v1{path}", json=json, headers=self._h())

    def delete(self, path):
        return self.c.delete(f"/api/v1{path}", headers=self._h())

    @property
    def id(self) -> int:
        return self.user["id"]


def ok(r, status=200):
    assert r.status_code == status, f"{r.status_code}: {r.text}"
    return r.json()


def err(r, status, code=None):
    assert r.status_code == status, f"{r.status_code}: {r.text}"
    body = r.json()
    assert "error" in body, body
    if code:
        assert body["error"]["code"] == code, body
    return body["error"]


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


PHONES = {"boss": "900000000", "head": "900000001", "asst2": "900000002", "asst3": "900000003",
          "store": "900000004", "seller": "900000005"}


def login(client: TestClient, who: str, password: str) -> Api:
    """who — PHONES kaliti yoki telefon raqamining o'zi."""
    r = client.post("/api/v1/auth/login", json={"phone": PHONES.get(who, who), "password": password})
    data = ok(r)
    return Api(client, data["access"], data["user"])


@pytest.fixture
def boss(client) -> Api:
    return login(client, "boss", BOSS_PASSWORD)


@pytest.fixture
def staff(client, boss) -> dict[str, Api]:
    """head (1-f), asst2 (2-f), asst3 (3-f), store (1-f), seller."""
    people = {
        "head": ("head_manager", 1), "asst2": ("assistant_manager", 2), "asst3": ("assistant_manager", 3),
        "store": ("storekeeper", 1), "seller": ("seller", None),
    }
    out = {"boss": boss}
    for name, (role, filial) in people.items():
        ok(boss.post("/users", {"full_name": name.title(), "phone": PHONES[name], "password": "Parol1234", "role": role,
                                "filial_id": filial}), 201)
        out[name] = login(client, name, "Parol1234")
    return out


# ---------- tez yordamchilar ----------
TODAY = None


def d0() -> str:
    return today().isoformat()


def make_raw(api: Api, filial_id=1, kg="100", price="40000", currency_="UZS", name="Futer", d=None) -> dict:
    return ok(api.post("/raw-materials", {"filial_id": filial_id, "name": name, "weight_kg": kg, "price_per_kg": price,
                                          "currency": currency_, "date": d or d0()}), 201)


def make_worker(api: Api, filial_id=1, position="tikuv", name=None) -> dict:
    return ok(api.post("/workers", {"filial_id": filial_id, "full_name": name or f"Hodim {position} {filial_id}",
                                    "position": position}), 201)


STAGE_PRICES = {"bichuv": 800, "overlok": 700, "tikuv": 2000, "raspa": 300, "chistka": 200, "piston": 250,
                "dazmol": 400, "upakovka": 300}


def make_model(api: Api, name="Futbolka", disabled=(), dtf=0, extras=None, prices=None) -> dict:
    """extras: {bo'lim: qo'shimcha xizmat} — har bir bo'limning o'z ichida."""
    prices = prices or STAGE_PRICES
    extras = extras or {}
    stages = [{"stage": s, "enabled": s not in disabled, "price_uzs": p, "extra_uzs": extras.get(s, 0)}
              for s, p in prices.items()]
    return ok(api.post("/models", {"name": name, "dtf_price_uzs": dtf, "stages": stages,
                                   "parts": [{"name": "old", "sort": 1}]}), 201)
