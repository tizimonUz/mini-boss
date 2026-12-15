"""Sotuv: chiqimsiz, to'g'ridan-to'g'ri filial omboridan. Tannarx va sof foyda (faqat boshliq)."""
import io

from conftest import d0, err, make_model, make_raw, make_worker, ok
from PIL import Image

ST = ["bichuv", "overlok", "tikuv", "raspa", "chistka", "piston", "dazmol", "upakovka"]


def produce(api, filial_id: int, qty: int, model_name="Ko'ylak", model=None, kg="2", price="40000") -> dict:
    """Filialda qty dona tayyor mahsulot (bichuv → upakovka modeli)."""
    m = model or make_model(api, model_name, disabled=("overlok", "tikuv", "raspa", "chistka", "piston", "dazmol"))
    raw = make_raw(api, filial_id=filial_id, kg="100", price=price)
    wb, wu = make_worker(api, filial_id, "bichuv"), make_worker(api, filial_id, "upakovka")
    b = ok(api.post("/batches", {"filial_id": filial_id, "materials": [{"raw_material_id": raw["id"], "kg": kg}]}),
           201)
    ok(api.post(f"/batches/{b['id']}/stage-works", {"stage": "bichuv", "date": d0(), "model_id": m["id"],
                                                    "entries": [{"worker_id": wb["id"], "qty": qty}]}), 201)
    ok(api.post(f"/batches/{b['id']}/stage-works", {"stage": "upakovka", "date": d0(),
                                                    "entries": [{"worker_id": wu["id"], "qty": qty}]}), 201)
    m["batch_id"] = b["id"]
    return m


def test_direct_sale_from_filial_stock(staff):
    """Chiqim yo'q: sotuvchi hamma filial omborini ko'radi va to'g'ridan-to'g'ri sotadi."""
    boss, a2, a3, seller = staff["boss"], staff["asst2"], staff["asst3"], staff["seller"]
    m = produce(boss, 1, 10, "Umumiy model")
    produce(a2, 2, 5, model=m)
    produce(a3, 3, 8, model=m)
    assert ok(a2.get("/stock")) == [{"filial_id": 2, "model_id": m["id"], "model_name": "Umumiy model", "color": None, "qty": 5}]

    allst = ok(seller.get("/seller/stock"))[0]
    assert allst["qty"] == 23
    assert allst["by_filial"] == [{"filial_id": 1, "qty": 10}, {"filial_id": 2, "qty": 5}, {"filial_id": 3, "qty": 8}]
    assert "cost" not in str(allst)
    only2 = ok(seller.get("/seller/stock", filial_id=2))
    assert only2[0]["qty"] == 5 and only2[0]["by_filial"] == [{"filial_id": 2, "qty": 5}]

    c = ok(seller.post("/clients", {"full_name": "Do'kon Anvar", "phone": "+998 90 111 22 33"}), 201)
    err(seller.post("/sales", {"client_id": c["id"], "date": d0(), "items": [{"model_id": m["id"], "qty": 1}]}),
        409, "PRICE_NOT_SET")
    ok(seller.put(f"/seller/prices/{m['id']}", {"price": "1000"}))
    s3 = ok(seller.post("/sales", {"client_id": c["id"], "date": d0(),
                                   "items": [{"model_id": m["id"], "qty": 3, "filial_id": 3}]}), 201)
    assert [(i["filial_id"], i["qty"]) for i in s3["items"]] == [(3, 3)]
    assert s3["cost_uzs"] is None and s3["items"][0]["profit_uzs"] is None  # sotuvchi tannarxni ko'rmaydi
    e = err(seller.post("/sales", {"client_id": c["id"], "date": d0(),
                                   "items": [{"model_id": m["id"], "qty": 6, "filial_id": 2}]}), 409,
            "INSUFFICIENT_STOCK")
    assert "2-filial" in e["message"] and e["details"]["filial_id"] == 2
    auto = ok(seller.post("/sales", {"client_id": c["id"], "date": d0(),
                                     "items": [{"model_id": m["id"], "qty": 12}]}), 201)
    assert [(i["filial_id"], i["qty"]) for i in auto["items"]] == [(1, 10), (2, 2)]
    st = ok(seller.get("/seller/stock"))[0]
    assert st["qty"] == 8 and st["by_filial"] == [{"filial_id": 2, "qty": 3}, {"filial_id": 3, "qty": 5}]
    assert ok(a2.get("/stock"))[0]["qty"] == 3  # filial omboridan to'g'ridan-to'g'ri ayirildi
    err(seller.post("/sales", {"client_id": c["id"], "date": d0(), "items": [{"model_id": m["id"], "qty": 9}]}),
        409, "INSUFFICIENT_STOCK")
    ok(seller.post(f"/sales/{auto['id']}/cancel"))
    err(seller.post(f"/sales/{auto['id']}/cancel"), 409, "ALREADY_CANCELLED")
    st = ok(seller.get("/seller/stock"))[0]
    assert st["by_filial"] == [{"filial_id": 1, "qty": 10}, {"filial_id": 2, "qty": 5}, {"filial_id": 3, "qty": 5}]
    reasons = {x["reason"] for x in ok(boss.get("/stock/moves", limit=200))["items"]}
    assert reasons == {"production", "sale", "sale_cancel"}
    assert ok(seller.get("/sales", filial_id=3))["total"] == 1
    assert ok(seller.get("/sales", status="cancelled"))["total"] == 1
    assert ok(boss.get("/stats/sales", filial_id=3))["totals"] == {"sales": 1, "qty": 3, "amount_uzs": 3000}


def test_usd_price_and_duplicate_lines(staff):
    seller = staff["seller"]
    m = produce(staff["boss"], 1, 40)
    c = ok(seller.post("/clients", {"full_name": "A"}), 201)
    ok(seller.put(f"/seller/prices/{m['id']}", {"price": "85000", "currency": "UZS"}))
    s = ok(seller.post("/sales", {"client_id": c["id"], "date": d0(),
                                  "items": [{"model_id": m["id"], "qty": 10},
                                            {"model_id": m["id"], "qty": 2, "price": "7.50", "currency": "USD"}]}), 201)
    # 10 × 85 000 + 2 × round(7.50 × 12 172.12 = 91 290.9 → 91 291)
    assert s["items"][1]["price_uzs"] == 91291 and s["total_uzs"] == 850000 + 2 * 91291
    assert ok(seller.get("/seller/stock"))[0]["qty"] == 28


def test_cost_and_profit_example(staff):
    """Foydalanuvchi misoli: matodan tayyor mahsulotgacha 200 000, boshliq +50 000 → tannarx 250 000;
    300 000 ga sotilsa sof foyda 50 000. Tannarxni faqat boshliq ko'radi."""
    boss, head, seller = staff["boss"], staff["head"], staff["seller"]
    prices = {"bichuv": 20000, "overlok": 10000, "tikuv": 30000, "raspa": 5000, "chistka": 5000, "piston": 10000,
              "dazmol": 10000, "upakovka": 10000}  # bo'limlar jami 100 000
    m = make_model(boss, "Kostyum", prices=prices)
    raw = make_raw(boss, kg="100", price="40000")
    b = ok(head.post("/batches", {"filial_id": 1, "materials": [{"raw_material_id": raw["id"], "kg": "25"}]}), 201)
    for s in ST:  # mato 25 kg × 40 000 = 1 000 000 / 10 dona = 100 000
        w = make_worker(boss, 1, s)
        body = {"stage": s, "date": d0(), "entries": [{"worker_id": w["id"], "qty": 10}]}
        if s == "bichuv":
            body["model_id"] = m["id"]
        ok(head.post(f"/batches/{b['id']}/stage-works", body), 201)

    cost = ok(boss.get(f"/batches/{b['id']}"))["cost"]
    assert cost["material_unit_uzs"] == 100000 and cost["wages_unit_uzs"] == 100000
    assert cost["production_unit_uzs"] == 200000 and cost["unit_cost_uzs"] == 200000
    assert ok(head.get(f"/batches/{b['id']}"))["cost"] is None  # bosh manager ko'rmaydi
    err(head.put(f"/batches/{b['id']}/overhead", {"overhead_uzs": 50000}), 403)
    d = ok(boss.put(f"/batches/{b['id']}/overhead", {"overhead_uzs": 50000}))
    assert d["cost"]["overhead_unit_uzs"] == 50000 and d["cost"]["unit_cost_uzs"] == 250000

    ok(seller.put(f"/seller/prices/{m['id']}", {"price": "300000"}))
    c = ok(seller.post("/clients", {"full_name": "Mijoz"}), 201)
    s = ok(seller.post("/sales", {"client_id": c["id"], "date": d0(), "items": [{"model_id": m["id"], "qty": 2}]}),
           201)
    assert s["total_uzs"] == 600000 and s["cost_uzs"] is None and s["profit_uzs"] is None
    bs = ok(boss.get(f"/sales/{s['id']}"))
    assert bs["cost_uzs"] == 500000 and bs["profit_uzs"] == 100000
    assert bs["items"][0]["cost_uzs"] == 500000 and bs["items"][0]["profit_uzs"] == 100000
    assert ok(seller.get(f"/sales/{s['id']}"))["profit_uzs"] is None
    err(seller.get("/stats/profit"), 403)

    pr = ok(boss.get("/stats/profit"))
    assert pr["totals"] == {"qty": 2, "revenue_uzs": 600000, "cost_uzs": 500000, "profit_uzs": 100000,
                            "margin_percent": 16.7}
    assert pr["by_model"][0]["avg_cost_uzs"] == 250000 and pr["by_model"][0]["profit_uzs"] == 100000
    ov = ok(boss.get("/stats/overview"))["totals"]
    assert ov["net_profit_uzs"] == 100000 and ov["cost_of_goods_uzs"] == 500000
    bc = ok(boss.get("/stats/batch-costs", in_stock="true"))
    assert bc[0]["unit_cost_uzs"] == 250000 and bc[0]["available_qty"] == 8 and bc[0]["sold_qty"] == 2
    stk = ok(boss.get("/stats/stock"))["finished"][0]
    assert stk["qty"] == 8 and stk["value_uzs"] == 8 * 250000 and stk["avg_cost_uzs"] == 250000

    # boshliq xarajatni keyin o'zgartirsa — foyda qayta hisoblanadi
    ok(boss.put(f"/batches/{b['id']}/overhead", {"overhead_uzs": 60000}))
    assert ok(boss.get(f"/sales/{s['id']}"))["profit_uzs"] == 600000 - 2 * 260000
    # sotilgan mahsulotni upakovkadan kamaytirib bo'lmaydi
    up = next(w for w in ok(boss.get(f"/batches/{b['id']}"))["works"] if w["stage"] == "upakovka")
    e = err(boss.patch(f"/stage-works/{up['id']}", {"qty": 1}), 409, "INSUFFICIENT_STOCK")
    assert b["code"] in e["message"]
    ok(boss.patch(f"/stage-works/{up['id']}", {"qty": 9}))  # 8 ta sotilmagandan 1 tasini kamaytirish mumkin
    # bekor qilingan sotuv foydadan chiqadi
    ok(seller.post(f"/sales/{s['id']}/cancel"))
    assert ok(boss.get("/stats/profit"))["totals"]["profit_uzs"] == 0


def test_fifo_between_batches(staff):
    """Ikki partiya har xil tannarxda: sotuv avval eski partiyadan olinadi."""
    boss, seller = staff["boss"], staff["seller"]
    m = produce(boss, 1, 10, "FIFO model", kg="1", price="50000")  # mato 50 000 / 10 = 5 000 + 1 100 = 6 100
    produce(boss, 1, 10, model=m, kg="2", price="50000")  # 100 000 / 10 = 10 000 + 1 100 = 11 100
    costs = {r["batch_id"]: r["unit_cost_uzs"] for r in ok(boss.get("/stats/batch-costs"))}
    assert sorted(costs.values()) == [6100, 11100]
    ok(seller.put(f"/seller/prices/{m['id']}", {"price": "20000"}))
    c = ok(seller.post("/clients", {"full_name": "B"}), 201)
    s = ok(seller.post("/sales", {"client_id": c["id"], "date": d0(), "items": [{"model_id": m["id"], "qty": 13}]}),
           201)
    bs = ok(boss.get(f"/sales/{s['id']}"))
    assert bs["cost_uzs"] == 10 * 6100 + 3 * 11100 and bs["profit_uzs"] == 13 * 20000 - bs["cost_uzs"]


def test_sale_validation(staff):
    seller = staff["seller"]
    err(seller.post("/sales", {"client_id": 999, "date": d0(), "items": [{"model_id": 1, "qty": 1}]}), 422)
    c = ok(seller.post("/clients", {"full_name": "A"}), 201)
    err(seller.post("/sales", {"client_id": c["id"], "date": d0(), "items": []}), 422)
    err(seller.post("/sales", {"client_id": c["id"], "date": d0(), "items": [{"model_id": 1, "qty": 0}]}), 422)
    err(seller.put("/seller/prices/1", {"price": "100.5", "currency": "UZS"}), 422)
    u = ok(seller.patch(f"/clients/{c['id']}", {"phone": "+998901234567"}))
    assert u["phone"] == "+998 90 123 45 67"


def test_photo_upload(boss):
    m = make_model(boss)
    buf = io.BytesIO()
    Image.new("RGB", (1200, 800), (200, 10, 10)).save(buf, "PNG")
    out = ok(boss.post(f"/models/{m['id']}/photo", files={"file": ("a.png", buf.getvalue(), "image/png")}))
    assert out["photo_url"].endswith(".png") and out["thumb_url"].endswith("_400.jpg")
    thumb = boss.c.get(out["thumb_url"])
    assert thumb.status_code == 200 and max(Image.open(io.BytesIO(thumb.content)).size) == 400
    err(boss.post(f"/models/{m['id']}/photo", files={"file": ("a.txt", b"salom", "text/plain")}), 422)
    gif = io.BytesIO()
    Image.new("RGB", (10, 10)).save(gif, "GIF")
    err(boss.post(f"/models/{m['id']}/photo", files={"file": ("a.gif", gif.getvalue(), "image/gif")}), 422)
    big = b"\xff\xd8" + b"0" * (5 * 1024 * 1024 + 10)
    err(boss.post(f"/models/{m['id']}/photo", files={"file": ("b.jpg", big, "image/jpeg")}), 413, "FILE_TOO_LARGE")


def test_storekeeper_gives_to_seller(staff):
    """Omborchi sotuvchiga beradi; sotuvchi avval o'zidagidan sotadi; bekor qilinsa o'ziga qaytadi; qaytarish."""
    boss, store, seller, a2 = staff["boss"], staff["store"], staff["seller"], staff["asst2"]
    m = produce(boss, 1, 100, "Teddi")
    ok(boss.patch(f"/models/{m['id']}", {"color": "Qizil"}))
    sellers = ok(store.get("/stock/sellers"))
    sid = sellers[0]["id"]
    assert [s["full_name"] for s in sellers] == ["Seller"]
    held = ok(store.post("/stock/handovers", {"seller_id": sid, "filial_id": 1, "date": d0(),
                                              "items": [{"model_id": m["id"], "qty": 60}]}), 201)
    assert [(h["model_name"], h["color"], h["qty"]) for h in held] == [("Teddi", "Qizil", 60)]
    assert ok(store.get("/stock"))[0]["qty"] == 40
    e = err(store.post("/stock/handovers", {"seller_id": sid, "filial_id": 1, "date": d0(),
                                            "items": [{"model_id": m["id"], "qty": 41}]}), 409, "INSUFFICIENT_STOCK")
    assert "Teddi" in e["message"]
    # omborchi boshqa filialga yoza olmaydi, sotuvchi berolmaydi
    err(store.post("/stock/handovers", {"seller_id": sid, "filial_id": 2, "date": d0(),
                                        "items": [{"model_id": m["id"], "qty": 1}]}), 403)
    err(seller.post("/stock/handovers", {"seller_id": sid, "filial_id": 1, "date": d0(),
                                         "items": [{"model_id": m["id"], "qty": 1}]}), 403)
    err(a2.post("/stock/handovers", {"seller_id": sid, "filial_id": 1, "date": d0(),
                                     "items": [{"model_id": m["id"], "qty": 1}]}), 403)

    st = ok(seller.get("/seller/stock"))[0]
    assert st["qty"] == 100 and st["mine"] == 60 and st["color"] == "Qizil"
    ok(seller.put(f"/seller/prices/{m['id']}", {"price": "1000"}))
    c = ok(seller.post("/clients", {"full_name": "Mijoz"}), 201)
    s1 = ok(seller.post("/sales", {"client_id": c["id"], "date": d0(), "items": [{"model_id": m["id"], "qty": 70}]}),
            201)
    assert [(i["seller_id"], i["qty"]) for i in s1["items"]] == [(sid, 60), (None, 10)]
    assert ok(store.get("/stock/held")) == [] and ok(store.get("/stock"))[0]["qty"] == 30
    ok(seller.post(f"/sales/{s1['id']}/cancel"))
    assert ok(store.get("/stock/held"))[0]["qty"] == 60 and ok(store.get("/stock"))[0]["qty"] == 40
    # sotilmagani qaytariladi
    held = ok(store.post("/stock/handovers", {"seller_id": sid, "filial_id": 1, "date": d0(), "kind": "return",
                                              "items": [{"model_id": m["id"], "qty": 15}]}), 201)
    assert held[0]["qty"] == 45 and ok(store.get("/stock"))[0]["qty"] == 55
    moves = ok(store.get("/stock/moves", reason="to_seller"))["items"]
    assert {(x["location"], x["qty_delta"], x["seller_name"]) for x in moves} == {("filial", -60, "Seller"),
                                                                                  ("seller", 60, "Seller")}
    # sotuv tannarxi partiyadan (FIFO) — boshliqqa ko'rinadi
    s2 = ok(seller.post("/sales", {"client_id": c["id"], "date": d0(), "items": [{"model_id": m["id"], "qty": 5}]}),
            201)
    assert ok(boss.get(f"/sales/{s2['id']}"))["cost_uzs"] > 0
