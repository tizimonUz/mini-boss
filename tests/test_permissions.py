"""TZ matritsasi: har bir "—" katagi uchun 403; bosh manager 2- va 3-filialda faqat o'qiydi."""
import pytest
from conftest import d0, err, make_model, make_raw, make_worker, ok

# (method, path, body) — har bir amal uchun vakil so'rov
FORBIDDEN = {
    "head": [
        ("post", "/raw-materials", lambda: {"filial_id": 1, "name": "X", "weight_kg": "1", "price_per_kg": "1",
                                            "date": d0()}),
        ("post", "/expenses", lambda: {"filial_id": 1, "name": "X", "amount": "1", "date": d0()}),
        ("post", "/issues", lambda: {"filial_id": 1, "date": d0(), "items": [{"model_id": 1, "qty": 1}]}),
        ("get", "/issues", None),
        ("get", "/seller/stock", None),
        ("get", "/clients", None),
        ("get", "/sales", None),
        ("put", "/seller/prices/1", lambda: {"price": "100", "currency": "UZS"}),
        ("get", "/stats/overview", None),
        ("get", "/users", None),
    ],
    "asst2": [
        ("get", "/clients", None), ("get", "/sales", None), ("get", "/seller/stock", None),
        ("get", "/stats/overview", None), ("get", "/activity", None), ("get", "/users", None),
    ],
    "store": [
        ("get", "/workers", None), ("get", "/batches", None), ("get", "/payroll?month=2026-12", None),
        ("get", "/advances", None), ("post", "/models", lambda: {"name": "X"}), ("get", "/sales", None),
        ("get", "/clients", None), ("get", "/stats/stock", None), ("get", "/activity", None),
        ("get", "/stage-works", None),
    ],
    "seller": [
        ("get", "/raw-materials", None), ("get", "/expenses", None), ("get", "/workers", None),
        ("post", "/models", lambda: {"name": "X"}), ("get", "/batches", None), ("get", "/stock", None),
        ("get", "/issues", None), ("get", "/payroll?month=2026-12", None), ("get", "/stats/sales", None),
        ("get", "/activity", None), ("get", "/stock/moves", None),
    ],
}


@pytest.mark.parametrize("who", list(FORBIDDEN))
def test_forbidden_cells(staff, who):
    api = staff[who]
    for method, path, body in FORBIDDEN[who]:
        if method == "get":
            r = api.c.get(f"/api/v1{path}", headers={"Authorization": f"Bearer {api.token}"})
        else:
            r = getattr(api, method)(path, body())
        assert r.status_code == 403, f"{who} {method} {path}: {r.status_code} {r.text}"
        assert r.json()["error"]["code"] == "FORBIDDEN"


def test_head_reads_all_writes_only_main(staff):
    boss, head = staff["boss"], staff["head"]
    make_raw(boss, filial_id=2)
    w2 = make_worker(boss, filial_id=2)
    assert ok(head.get("/raw-materials", filial_id=2))["total"] == 1
    assert ok(head.get("/workers", filial_id=2))["total"] == 1
    assert ok(head.get("/expenses", filial_id=3))["total"] == 0
    assert ok(head.get("/stock", filial_id=2)) == []
    # 2-filialga yozish — 403
    err(head.post("/workers", {"filial_id": 2, "full_name": "A", "position": "tikuv"}), 403)
    err(head.patch(f"/workers/{w2['id']}", {"full_name": "B"}), 403)
    err(head.post("/advances", {"worker_id": w2["id"], "amount_uzs": 1000, "date": d0()}), 403)
    r = make_raw(boss, filial_id=2, kg="10")
    err(head.post("/batches", {"filial_id": 2, "materials": [{"raw_material_id": r["id"], "kg": "1"}]}), 403)
    # 1-filialga yozadi
    make_worker(head, filial_id=1)
    r1 = make_raw(boss, filial_id=1, kg="10")
    ok(head.post("/batches", {"filial_id": 1, "materials": [{"raw_material_id": r1["id"], "kg": "1"}]}), 201)
    assert ok(head.get("/payroll", month="2026-12", filial_id=3))["filial_id"] == 3


def test_assistant_only_own_filial(staff):
    boss, a2 = staff["boss"], staff["asst2"]
    make_raw(boss, filial_id=3)
    err(a2.get("/raw-materials", filial_id=3), 403)
    assert ok(a2.get("/raw-materials"))["total"] == 0  # avtomatik o'z filiali
    make_raw(a2, filial_id=2)
    err(a2.post("/raw-materials", {"filial_id": 3, "name": "X", "weight_kg": "1", "price_per_kg": "1",
                                   "date": d0()}), 403)
    w3 = make_worker(boss, filial_id=3)
    err(a2.get(f"/workers/{w3['id']}"), 403)
    make_worker(a2, filial_id=2)
    m = make_model(a2)  # modellar — umumiy katalog, yordamchi ham qo'shadi
    assert ok(staff["store"].get(f"/models/{m['id']}"))["id"] == m["id"]
    err(staff["store"].patch(f"/models/{m['id']}", {"name": "Y"}), 403)


def test_storekeeper_scope(staff):
    store = staff["store"]
    make_raw(store, filial_id=1)
    err(store.post("/raw-materials", {"filial_id": 2, "name": "X", "weight_kg": "1", "price_per_kg": "1",
                                      "date": d0()}), 403)
    ok(store.post("/expenses", {"filial_id": 1, "name": "Ip", "amount": "1000", "date": d0()}), 201)
    err(store.get("/expenses", filial_id=2), 403)
    assert ok(store.get("/stock")) == []
    assert ok(store.get("/issues"))["total"] == 0


def test_activity_feed(staff):
    boss, head, a2 = staff["boss"], staff["head"], staff["asst2"]
    make_raw(a2, filial_id=2, name="A2 lot")
    make_raw(boss, filial_id=3, name="Boss lot")
    ok(boss.post("/clients", {"full_name": "Mijoz"}), 201)
    all_ = ok(boss.get("/activity", limit=200))
    texts = [i["text"] for i in all_["items"]]
    assert any("A2 lot" in t for t in texts) and any("Boss lot" in t for t in texts)
    item = next(i for i in all_["items"] if "A2 lot" in i["text"])
    assert item["after"]["name"] == "A2 lot" and item["role"] == "assistant_manager" and item["filial_id"] == 2
    seen = [i["text"] for i in ok(head.get("/activity", limit=200))["items"]]
    assert any("A2 lot" in t for t in seen)
    assert not any("Boss lot" in t for t in seen)
    assert not any("Mijoz" in t for t in seen)
    # lenta faqat o'qish uchun — o'chirish yo'li yo'q
    assert boss.delete(f"/activity/{item['id']}").status_code in (404, 405)
