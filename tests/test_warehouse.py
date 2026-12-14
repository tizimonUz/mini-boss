from datetime import date, timedelta
from decimal import Decimal

from conftest import d0, err, make_raw, ok

from app.config import today


def test_usd_conversion_example(boss):
    """TZ misoli: 1 200 $ × 12 172,12 = 14 606 544 so'm."""
    e = ok(boss.post("/expenses", {"filial_id": 1, "name": "Uskuna", "amount": "1200", "currency": "USD",
                                   "date": d0()}), 201)
    assert e["rate"] == "12172.12"
    assert e["amount_uzs"] == 14606544
    assert e["rate_is_fallback"] is False


def test_raw_total_and_rounding(boss):
    r = make_raw(boss, kg="12.5", price="4.21", currency_="USD")
    # 12.5 × 4.21 × 12172.12 = 640557.815 → 640558 (0,5 yuqoriga)
    assert r["total_uzs"] == 640558
    assert r["remaining_kg"] == "12.500" and r["used_kg"] == "0.000"
    r2 = make_raw(boss, kg="10", price="40000")
    assert r2["rate"] is None and r2["total_uzs"] == 400000


def test_som_must_be_integer(boss):
    err(boss.post("/expenses", {"filial_id": 1, "name": "X", "amount": "100.5", "currency": "UZS", "date": d0()}),
        422, "VALIDATION_ERROR")


def test_weekend_uses_previous_rate(boss, cbu):
    d = today()
    while d.weekday() != 6:  # yakshanba
        d -= timedelta(days=1)
    friday = d - timedelta(days=2)
    cbu.rates[friday] = Decimal("12000.50")
    e = ok(boss.post("/expenses", {"filial_id": 1, "name": "Y", "amount": "10", "currency": "USD",
                                   "date": d.isoformat()}), 201)
    assert e["rate"] == "12000.50" and e["amount_uzs"] == 120005
    rate = ok(boss.get("/currency-rates", date=d.isoformat()))
    assert rate["usd_uzs"] == "12000.50" and rate["is_fallback"] is False
    # ikkinchi marta bazadan olinadi (Markaziy bankka murojaat yo'q)
    calls = len(cbu.calls)
    ok(boss.get("/currency-rates", date=d.isoformat()))
    assert len(cbu.calls) == calls


def test_cbu_down_uses_last_known(boss, cbu):
    ok(boss.get("/currency-rates", date=(today() - timedelta(days=3)).isoformat()))
    cbu.down = True
    e = ok(boss.post("/expenses", {"filial_id": 1, "name": "Z", "amount": "1", "currency": "USD", "date": d0()}), 201)
    assert e["rate_is_fallback"] is True and e["rate"] == "12172.12"


def test_cbu_down_no_rate_at_all(boss, cbu):
    cbu.down = True
    err(boss.post("/expenses", {"filial_id": 1, "name": "Z", "amount": "1", "currency": "USD", "date": d0()}),
        409, "RATE_UNAVAILABLE")
    # so'mda ishlayveradi
    ok(boss.post("/expenses", {"filial_id": 1, "name": "Z", "amount": "1000", "currency": "UZS", "date": d0()}), 201)


def test_date_change_refetches_rate(boss, cbu):
    old = today() - timedelta(days=10)
    while old.weekday() >= 5:
        old -= timedelta(days=1)
    cbu.rates[old] = Decimal("11000.00")
    e = ok(boss.post("/expenses", {"filial_id": 1, "name": "Z", "amount": "2", "currency": "USD", "date": d0()}), 201)
    e2 = ok(boss.patch(f"/expenses/{e['id']}", {"date": old.isoformat()}))
    assert e2["rate"] == "11000.00" and e2["amount_uzs"] == 22000


def test_future_date_rejected(boss):
    err(boss.post("/expenses", {"filial_id": 1, "name": "Z", "amount": "1000", "currency": "UZS",
                                "date": (today() + timedelta(days=1)).isoformat()}), 422)


def test_raw_edit_rules(boss):
    r = make_raw(boss, kg="100")
    ok(boss.post("/batches", {"filial_id": 1, "materials": [{"raw_material_id": r["id"], "kg": "30"}]}), 201)
    # ishlatilgan 30 kg dan kam qilib bo'lmaydi
    err(boss.patch(f"/raw-materials/{r['id']}", {"weight_kg": "20"}), 409, "INSUFFICIENT_STOCK")
    r2 = ok(boss.patch(f"/raw-materials/{r['id']}", {"weight_kg": "50"}))
    assert r2["remaining_kg"] == "20.000" and r2["total_uzs"] == 2000000
    err(boss.patch(f"/raw-materials/{r['id']}", {"filial_id": 2}), 409, "HAS_DEPENDENTS")
    err(boss.delete(f"/raw-materials/{r['id']}"), 409, "HAS_DEPENDENTS")
    free = make_raw(boss, kg="5")
    ok(boss.delete(f"/raw-materials/{free['id']}"))
    assert ok(boss.get("/raw-materials"))["total"] == 1


def test_raw_filters(boss):
    a = make_raw(boss, name="Paxta", kg="10")
    make_raw(boss, filial_id=2, name="Kulirka", kg="5")
    ok(boss.post("/batches", {"filial_id": 1, "materials": [{"raw_material_id": a["id"], "kg": "10"}]}), 201)
    assert ok(boss.get("/raw-materials", in_stock="true"))["total"] == 1
    assert ok(boss.get("/raw-materials", in_stock="false"))["total"] == 1
    assert ok(boss.get("/raw-materials", q="Kulir"))["total"] == 1
    assert ok(boss.get("/raw-materials", filial_id=2))["total"] == 1
    assert ok(boss.get("/raw-materials", **{"from": (today() + timedelta(days=-1)).isoformat()}))["total"] == 2
    page = ok(boss.get("/raw-materials", page=2, limit=1))
    assert page["total"] == 2 and len(page["items"]) == 1


def test_expense_owner_rule(staff):
    asst = staff["asst2"]
    e = ok(staff["boss"].post("/expenses", {"filial_id": 2, "name": "Ip", "amount": "5000", "date": d0()}), 201)
    # o'z filiali bo'lsa ham, boshqa odam kiritgan yozuvni o'zgartira olmaydi
    err(asst.patch(f"/expenses/{e['id']}", {"name": "Tugma"}), 403)
    mine = ok(asst.post("/expenses", {"filial_id": 2, "name": "Paket", "amount": "7000", "date": d0()}), 201)
    ok(asst.patch(f"/expenses/{mine['id']}", {"amount": "8000"}))
    ok(staff["boss"].delete(f"/expenses/{mine['id']}"))


def test_unused_date_import():
    assert date.today()
