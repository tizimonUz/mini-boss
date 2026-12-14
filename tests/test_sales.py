import io
from decimal import Decimal

from conftest import d0, err, make_model, make_raw, make_worker, ok
from PIL import Image


def produce(api, filial_id: int, qty: int, model_name="Ko'ylak") -> dict:
    """Filialda qty dona tayyor mahsulot (bichuv → upakovka modeli)."""
    m = make_model(api, model_name, disabled=("overlok", "tikuv", "raspa", "chistka", "piston", "dazmol"))
    raw = make_raw(api, filial_id=filial_id, kg="10")
    wb, wu = make_worker(api, filial_id, "bichuv"), make_worker(api, filial_id, "upakovka")
    b = ok(api.post("/batches", {"filial_id": filial_id, "materials": [{"raw_material_id": raw["id"], "kg": "2"}]}),
           201)
    ok(api.post(f"/batches/{b['id']}/stage-works", {"stage": "bichuv", "date": d0(), "model_id": m["id"],
                                                    "entries": [{"worker_id": wb["id"], "qty": qty}]}), 201)
    ok(api.post(f"/batches/{b['id']}/stage-works", {"stage": "upakovka", "date": d0(),
                                                    "entries": [{"worker_id": wu["id"], "qty": qty}]}), 201)
    return m


def test_issue_and_sale_flow(staff):
    boss, a2, seller, head, store = staff["boss"], staff["asst2"], staff["seller"], staff["head"], staff["store"]
    m = produce(a2, 2, 50)
    assert ok(a2.get("/stock")) == [{"location": "filial", "filial_id": 2, "model_id": m["id"],
                                     "model_name": "Ko'ylak", "qty": 50}]
    err(head.post("/issues", {"filial_id": 2, "date": d0(), "items": [{"model_id": m["id"], "qty": 1}]}), 403)
    err(store.post("/issues", {"filial_id": 2, "date": d0(), "items": [{"model_id": m["id"], "qty": 1}]}), 403)
    e = err(a2.post("/issues", {"filial_id": 2, "date": d0(), "items": [{"model_id": m["id"], "qty": 51}]}), 409,
            "INSUFFICIENT_STOCK")
    assert "Ko'ylak" in e["message"] and e["details"]["model_id"] == m["id"]
    iss = ok(a2.post("/issues", {"filial_id": 2, "date": d0(),
                                 "items": [{"model_id": m["id"], "qty": 30}, {"model_id": m["id"], "qty": 10}]}), 201)
    assert iss["total_qty"] == 40 and len(iss["items"]) == 1
    assert ok(a2.get("/stock"))[0]["qty"] == 10
    st = ok(seller.get("/seller/stock"))
    assert st[0]["qty"] == 40 and st[0]["price"] is None

    client = ok(seller.post("/clients", {"full_name": "Do'kon Anvar", "phone": "+998 90 111 22 33"}), 201)
    err(seller.post("/sales", {"client_id": client["id"], "date": d0(), "items": [{"model_id": m["id"], "qty": 1}]}),
        409, "PRICE_NOT_SET")
    p = ok(seller.put(f"/seller/prices/{m['id']}", {"price": "85000", "currency": "UZS"}))
    assert p["price"] == "85000.00"
    s = ok(seller.post("/sales", {"client_id": client["id"], "date": d0(),
                                  "items": [{"model_id": m["id"], "qty": 10},
                                            {"model_id": m["id"], "qty": 2, "price": "7.50", "currency": "USD"}]}), 201)
    # 10 × 85 000 + 2 × round(7.50 × 12 172.12 = 91 290.9 → 91 291)
    assert s["items"][1]["price_uzs"] == 91291
    assert s["total_uzs"] == 850000 + 2 * 91291 and s["status"] == "active"
    assert ok(seller.get("/seller/stock"))[0]["qty"] == 28
    err(seller.post("/sales", {"client_id": client["id"], "date": d0(),
                               "items": [{"model_id": m["id"], "qty": 29}]}), 409, "INSUFFICIENT_STOCK")

    # chiqimni bekor qilish: sotuvchi zaxirasi yetmasa — 409
    err(a2.delete(f"/issues/{iss['id']}"), 409, "INSUFFICIENT_STOCK")
    c = ok(boss.post(f"/sales/{s['id']}/cancel"))
    assert c["status"] == "cancelled"
    err(boss.post(f"/sales/{s['id']}/cancel"), 409, "ALREADY_CANCELLED")
    assert ok(seller.get("/seller/stock"))[0]["qty"] == 40
    ok(a2.delete(f"/issues/{iss['id']}"))
    assert ok(a2.get("/stock"))[0]["qty"] == 50
    assert ok(seller.get("/seller/stock"))[0]["qty"] == 0
    reasons = {x["reason"] for x in ok(boss.get("/stock/moves", limit=100))["items"]}
    assert reasons == {"production", "issue", "issue_cancel", "sale", "sale_cancel"}
    assert ok(seller.get("/sales", status="cancelled"))["total"] == 1
    assert ok(seller.get("/sales", client_id=client["id"]))["items"][0]["client_name"] == "Do'kon Anvar"


def test_seller_stock_by_filial(staff):
    """Sotuvchi hamma filial mahsulotini sotadi; filtr bilan faqat bitta filialnikini ko'radi."""
    boss, a2, a3, store, seller = staff["boss"], staff["asst2"], staff["asst3"], staff["store"], staff["seller"]
    m = produce(boss, 1, 10, "Umumiy model")
    for api, fid in ((a2, 2), (a3, 3)):
        raw = make_raw(api, filial_id=fid, kg="5")
        wb, wu = make_worker(api, fid, "bichuv"), make_worker(api, fid, "upakovka")
        b = ok(api.post("/batches", {"filial_id": fid, "materials": [{"raw_material_id": raw["id"], "kg": "1"}]}),
               201)
        ok(api.post(f"/batches/{b['id']}/stage-works", {"stage": "bichuv", "date": d0(), "model_id": m["id"],
                                                        "entries": [{"worker_id": wb["id"], "qty": 8}]}), 201)
        ok(api.post(f"/batches/{b['id']}/stage-works", {"stage": "upakovka", "date": d0(),
                                                        "entries": [{"worker_id": wu["id"], "qty": 8}]}), 201)
    ok(store.post("/issues", {"filial_id": 1, "date": d0(), "items": [{"model_id": m["id"], "qty": 10}]}), 201)
    ok(a2.post("/issues", {"filial_id": 2, "date": d0(), "items": [{"model_id": m["id"], "qty": 5}]}), 201)
    iss3 = ok(a3.post("/issues", {"filial_id": 3, "date": d0(), "items": [{"model_id": m["id"], "qty": 8}]}), 201)

    allst = ok(seller.get("/seller/stock"))[0]
    assert allst["qty"] == 23
    assert allst["by_filial"] == [{"filial_id": 1, "qty": 10}, {"filial_id": 2, "qty": 5}, {"filial_id": 3, "qty": 8}]
    only2 = ok(seller.get("/seller/stock", filial_id=2))
    assert only2[0]["qty"] == 5 and only2[0]["by_filial"] == [{"filial_id": 2, "qty": 5}]
    assert ok(seller.get("/seller/stock", filial_id=1))[0]["qty"] == 10

    ok(seller.put(f"/seller/prices/{m['id']}", {"price": "1000"}))
    c = ok(seller.post("/clients", {"full_name": "Mijoz"}), 201)
    # aniq filialdan
    s3 = ok(seller.post("/sales", {"client_id": c["id"], "date": d0(),
                                   "items": [{"model_id": m["id"], "qty": 3, "filial_id": 3}]}), 201)
    assert [(i["filial_id"], i["qty"]) for i in s3["items"]] == [(3, 3)]
    e = err(seller.post("/sales", {"client_id": c["id"], "date": d0(),
                                   "items": [{"model_id": m["id"], "qty": 6, "filial_id": 2}]}), 409,
            "INSUFFICIENT_STOCK")
    assert "2-filial" in e["message"] and e["details"]["filial_id"] == 2
    # avtomatik: 1-filialdan boshlab
    auto = ok(seller.post("/sales", {"client_id": c["id"], "date": d0(),
                                     "items": [{"model_id": m["id"], "qty": 12}]}), 201)
    assert [(i["filial_id"], i["qty"]) for i in auto["items"]] == [(1, 10), (2, 2)]
    assert auto["total_uzs"] == 12000
    st = ok(seller.get("/seller/stock"))[0]
    assert st["qty"] == 8 and st["by_filial"] == [{"filial_id": 2, "qty": 3}, {"filial_id": 3, "qty": 5}]
    err(seller.post("/sales", {"client_id": c["id"], "date": d0(), "items": [{"model_id": m["id"], "qty": 9}]}),
        409, "INSUFFICIENT_STOCK")
    assert ok(seller.get("/sales", filial_id=1))["total"] == 1
    assert ok(seller.get("/sales", filial_id=3))["total"] == 1
    # 3-filial chiqimini bekor qilib bo'lmaydi: sotuvchida 3-filialdan atigi 5 dona qoldi
    err(a3.delete(f"/issues/{iss3['id']}"), 409, "INSUFFICIENT_STOCK")
    # bekor qilingan sotuv o'z filialiga qaytadi
    ok(seller.post(f"/sales/{auto['id']}/cancel"))
    st = ok(seller.get("/seller/stock"))[0]
    assert st["by_filial"] == [{"filial_id": 1, "qty": 10}, {"filial_id": 2, "qty": 5}, {"filial_id": 3, "qty": 5}]
    ss = ok(boss.get("/stats/sales", filial_id=3))
    assert ss["totals"] == {"sales": 1, "qty": 3, "amount_uzs": 3000}
    assert ok(boss.get("/stock", location="seller", filial_id=3))[0]["qty"] == 5


def test_storekeeper_issues_main_filial(staff):
    m = produce(staff["boss"], 1, 5)
    ok(staff["store"].post("/issues", {"filial_id": 1, "date": d0(), "items": [{"model_id": m["id"], "qty": 5}]}), 201)
    assert ok(staff["seller"].get("/seller/stock"))[0]["qty"] == 5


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
    r = boss.post(f"/models/{m['id']}/photo", files={"file": ("a.png", buf.getvalue(), "image/png")})
    out = ok(r)
    assert out["photo_url"].endswith(".png") and out["thumb_url"].endswith("_400.jpg")
    thumb = boss.c.get(out["thumb_url"])
    assert thumb.status_code == 200
    assert max(Image.open(io.BytesIO(thumb.content)).size) == 400
    err(boss.post(f"/models/{m['id']}/photo", files={"file": ("a.txt", b"salom", "text/plain")}), 422)
    gif = io.BytesIO()
    Image.new("RGB", (10, 10)).save(gif, "GIF")
    err(boss.post(f"/models/{m['id']}/photo", files={"file": ("a.gif", gif.getvalue(), "image/gif")}), 422)
    big = b"\xff\xd8" + b"0" * (5 * 1024 * 1024 + 10)
    err(boss.post(f"/models/{m['id']}/photo", files={"file": ("b.jpg", big, "image/jpeg")}), 413, "FILE_TOO_LARGE")


def test_decimal_unused():
    assert Decimal("1")
