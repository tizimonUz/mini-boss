from datetime import date, timedelta

from conftest import err, make_model, make_raw, make_worker, ok
from test_sales import produce

from app.config import today


def prev_month_day(day: int = 10) -> date:
    first = today().replace(day=1)
    p = first - timedelta(days=1)
    return p.replace(day=min(day, 28))


def ym(d: date) -> str:
    return d.strftime("%Y-%m")


def test_payroll_manual_calc(boss):
    """O'tgan oy: 100 × 800 = 80 000 ishladi, 30 000 avans, 40 000 oylik → qoldiq 10 000.
    Shu oy: 50 × 800 = 40 000, avans 60 000 → qoldiq −10 000 (qarz)."""
    m = make_model(boss)
    raw = make_raw(boss, kg="10", d=prev_month_day(1).isoformat())
    w = make_worker(boss, 1, "bichuv", "Aziza")
    pm, cm = prev_month_day(10), today()
    b = ok(boss.post("/batches", {"filial_id": 1, "materials": [{"raw_material_id": raw["id"], "kg": "5"}]}), 201)
    ok(boss.post(f"/batches/{b['id']}/stage-works", {"stage": "bichuv", "date": pm.isoformat(), "model_id": m["id"],
                                                     "entries": [{"worker_id": w["id"], "qty": 100}]}), 201)
    ok(boss.post("/advances", {"worker_id": w["id"], "amount_uzs": 30000, "date": pm.isoformat()}), 201)
    p = ok(boss.post("/salary-payments", {"worker_id": w["id"], "period": ym(pm), "amount_uzs": 40000,
                                          "date": pm.isoformat()}), 201)
    assert p["balance_uzs"] == 10000 and p["warning"] is None

    prev = ok(boss.get("/payroll", month=ym(pm), filial_id=1))
    row = next(r for r in prev["rows"] if r["worker_id"] == w["id"])
    assert (row["opening_uzs"], row["earned_uzs"], row["advances_uzs"], row["paid_uzs"], row["closing_uzs"]) == \
           (0, 80000, 30000, 40000, 10000)

    ok(boss.post(f"/batches/{b['id']}/stage-works", {"stage": "bichuv", "date": cm.isoformat(),
                                                     "entries": [{"worker_id": w["id"], "qty": 50}]}), 201)
    a = ok(boss.post("/advances", {"worker_id": w["id"], "amount_uzs": 60000, "date": cm.isoformat()}), 201)
    assert a["warning"] == "NEGATIVE_BALANCE" and a["balance_uzs"] == -10000
    cur = ok(boss.get("/payroll", month=ym(cm), filial_id=1))
    row = next(r for r in cur["rows"] if r["worker_id"] == w["id"])
    assert (row["opening_uzs"], row["earned_uzs"], row["advances_uzs"], row["closing_uzs"]) == \
           (10000, 40000, 60000, -10000)
    det = ok(boss.get(f"/payroll/{w['id']}", month=ym(cm)))
    assert det["summary"]["closing_uzs"] == -10000
    assert sum(x["amount_uzs"] for x in det["works"]) == det["summary"]["earned_uzs"]
    assert det["works"][0]["batch_code"] == b["code"] and det["works"][0]["stage_name"] == "Bichuv"
    # avansni o'chirish qoldiqni tiklaydi
    ok(boss.delete(f"/advances/{a['id']}"))
    assert ok(boss.get(f"/payroll/{w['id']}", month=ym(cm)))["summary"]["closing_uzs"] == 50000
    # ishdan bo'shagan, lekin qoldig'i bor hodim hisobotda qoladi
    ok(boss.patch(f"/workers/{w['id']}", {"is_active": False}))
    assert any(r["worker_id"] == w["id"] for r in ok(boss.get("/payroll", month=ym(cm)))["rows"])


def test_payroll_permissions(staff):
    boss, a2, head = staff["boss"], staff["asst2"], staff["head"]
    w2 = make_worker(boss, 2, "tikuv")
    w3 = make_worker(boss, 3, "tikuv")
    ok(a2.post("/advances", {"worker_id": w2["id"], "amount_uzs": 1000, "date": today().isoformat()}), 201)
    err(a2.post("/advances", {"worker_id": w3["id"], "amount_uzs": 1000, "date": today().isoformat()}), 403)
    err(a2.get(f"/payroll/{w3['id']}", month=ym(today())), 403)
    assert ok(head.get(f"/payroll/{w3['id']}", month=ym(today())))["summary"]["worker_id"] == w3["id"]
    err(head.post("/salary-payments", {"worker_id": w3["id"], "period": ym(today()), "amount_uzs": 1,
                                       "date": today().isoformat()}), 403)
    assert ok(a2.get("/advances"))["total"] == 1
    err(boss.post("/salary-payments", {"worker_id": w2["id"], "period": "2026-13", "amount_uzs": 1,
                                       "date": today().isoformat()}), 422)


def test_stats_match_lists(staff):
    boss, a2, seller = staff["boss"], staff["asst2"], staff["seller"]
    d = today().isoformat()
    m = produce(boss, 1, 30, "Model A")
    produce(a2, 2, 20, "Model B")
    ok(boss.post("/expenses", {"filial_id": 1, "name": "Ip", "amount": "120000", "date": d}), 201)
    ok(boss.post("/expenses", {"filial_id": 2, "name": "Ip", "amount": "5", "currency": "USD", "date": d}), 201)
    ok(staff["store"].post("/issues", {"filial_id": 1, "date": d, "items": [{"model_id": m["id"], "qty": 20}]}), 201)
    ok(seller.put(f"/seller/prices/{m['id']}", {"price": "50000"}))
    c = ok(seller.post("/clients", {"full_name": "Mijoz"}), 201)
    ok(seller.post("/sales", {"client_id": c["id"], "date": d, "items": [{"model_id": m["id"], "qty": 5}]}), 201)
    s2 = ok(seller.post("/sales", {"client_id": c["id"], "date": d, "items": [{"model_id": m["id"], "qty": 3}]}), 201)
    ok(seller.post(f"/sales/{s2['id']}/cancel"))

    period = {"from": d, "to": d}
    ov = ok(boss.get("/stats/overview", **period))
    sales = ok(boss.get("/sales", status="active", limit=500, **period))["items"]
    exps = ok(boss.get("/expenses", limit=500, **period))["items"]
    raws = ok(boss.get("/raw-materials", limit=500, **period))["items"]
    works = ok(boss.get("/stage-works", limit=500, **period))["items"]
    t = ov["totals"]
    assert t["revenue_uzs"] == sum(s["total_uzs"] for s in sales) == 250000
    assert t["sold_qty"] == 5 and t["sales_count"] == 1
    assert t["expenses_uzs"] == sum(e["amount_uzs"] for e in exps)
    assert t["raw_purchase_uzs"] == sum(r["total_uzs"] for r in raws)
    assert t["wages_uzs"] == sum(w["amount_uzs"] for w in works)
    assert t["produced_qty"] == sum(w["qty"] for w in works if w["stage"] == "upakovka") == 50
    assert t["simple_profit_uzs"] == t["revenue_uzs"] - t["raw_purchase_uzs"] - t["expenses_uzs"] - t["wages_uzs"]
    assert sum(r["wages_uzs"] for r in ov["by_filial"]) == t["wages_uzs"]
    f1 = ok(boss.get("/stats/overview", filial_id=1, **period))
    assert len(f1["by_filial"]) == 1 and f1["totals"]["revenue_uzs"] == 250000  # sotilgani 1-filial mahsuloti
    f2 = ok(boss.get("/stats/overview", filial_id=2, **period))["totals"]
    assert f2["revenue_uzs"] == 0
    assert f2["simple_profit_uzs"] == -(f2["raw_purchase_uzs"] + f2["expenses_uzs"] + f2["wages_uzs"])
    assert sum(r["revenue_uzs"] for r in ov["by_filial"]) == t["revenue_uzs"]
    assert sum(r["simple_profit_uzs"] for r in ov["by_filial"]) == t["simple_profit_uzs"]

    prod = ok(boss.get("/stats/production", **period))
    bs = {x["stage"]: x for x in prod["by_stage"]}
    assert bs["upakovka"]["done"] == 50 and bs["bichuv"]["done"] == 50
    assert prod["totals"]["open_batches"] == 0
    assert sum(x["produced"] for x in prod["by_model"]) == 50

    ws = ok(boss.get("/stats/workers", **period))
    assert ws["totals"]["earned_uzs"] == t["wages_uzs"]
    ranks = [r["earned_uzs"] for r in ws["ranking"]]
    assert ranks == sorted(ranks, reverse=True) and ws["ranking"][0]["rank"] == 1
    idle = make_worker(boss, 3, "dazmol", "Bo'sh hodim")
    assert any(x["worker_id"] == idle["id"] for x in ok(boss.get("/stats/workers", **period))["idle_active_workers"])

    st = ok(boss.get("/stats/stock"))
    assert st["totals"]["finished_qty"] == 30 and st["totals"]["seller_qty"] == 15
    assert st["totals"]["raw_kg"] == "16.000"

    ss = ok(boss.get("/stats/sales", **period))
    assert ss["totals"]["amount_uzs"] == 250000 == sum(x["amount_uzs"] for x in ss["by_model"])
    assert sum(x["amount_uzs"] for x in ss["by_client"]) == sum(x["amount_uzs"] for x in ss["by_day"]) == 250000

    fin = ok(boss.get("/stats/finance", **period))
    assert fin["totals"]["revenue_uzs"] == t["revenue_uzs"]
    assert fin["totals"]["expenses_uzs"] == t["expenses_uzs"]
    assert fin["totals"]["raw_purchase_uzs"] == t["raw_purchase_uzs"]
    assert fin["totals"]["wages_uzs"] == t["wages_uzs"]
    assert sum(x["amount_uzs"] for x in fin["expenses_by_name"]) == t["expenses_uzs"]
    assert sum(x["revenue_uzs"] for x in fin["by_filial_month"] if x["filial_id"] == 1) == 250000
    assert ss["by_filial"] == [{"filial_id": 1, "filial_name": "1-filial", "sales": 1, "qty": 5, "amount_uzs": 250000}]
    err(staff["head"].get("/stats/finance"), 403)
