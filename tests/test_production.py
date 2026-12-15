import threading
import time
import uuid

import httpx
import pytest
import uvicorn
from conftest import d0, err, make_model, make_raw, make_worker, ok

from app.main import app

ST = ["bichuv", "overlok", "tikuv", "raspa", "chistka", "piston", "dazmol", "upakovka"]


@pytest.fixture
def shop(boss):
    """1-filial: har bosqichga bitta hodim, 100 kg xomashyo, pistonsiz model."""
    workers = {s: make_worker(boss, 1, s, f"{s.title()} ishchi") for s in ST}
    raw = make_raw(boss, kg="100", price="45000")
    model = make_model(boss, "Futbolka", disabled=("piston",))
    batch = ok(boss.post("/batches", {"filial_id": 1, "materials": [{"raw_material_id": raw["id"], "kg": "30"}]}),
               201)
    return {"w": workers, "raw": raw, "model": model, "batch": batch}


def work(api, batch_id, stage, qty, worker_id, model_id=None, extra=None):
    body = {"stage": stage, "date": d0(), "entries": [{"worker_id": worker_id, "qty": qty}] + (extra or [])}
    if model_id:
        body["model_id"] = model_id
    return api.post(f"/batches/{batch_id}/stage-works", body)


def stages_of(detail):
    return {s["stage"]: s for s in detail["stages"]}


def test_full_chain(boss, shop):
    b, w, m = shop["batch"], shop["w"], shop["model"]
    assert b["code"] == "P1-00001" and b["status"] == "open" and b["total_kg"] == "30.000"
    assert ok(boss.get(f"/raw-materials/{shop['raw']['id']}"))["remaining_kg"] == "70.000"
    extra = make_worker(boss, 1, "bichuv", "Ikkinchi bichuvchi")
    r = ok(work(boss, b["id"], "bichuv", 60, w["bichuv"]["id"], m["id"],
                extra=[{"worker_id": extra["id"], "qty": 40}]), 201)
    assert r["batch"]["cut_qty"] == 100 and r["batch"]["model_id"] == m["id"]
    ok(work(boss, b["id"], "overlok", 100, w["overlok"]["id"]), 201)
    ok(work(boss, b["id"], "tikuv", 98, w["tikuv"]["id"]), 201)
    ok(boss.post(f"/batches/{b['id']}/defects", {"stage": "tikuv", "qty": 2, "note": "Chok", "date": d0()}), 201)
    for s in ("raspa", "chistka"):
        ok(work(boss, b["id"], s, 98, w[s]["id"]), 201)
    err(work(boss, b["id"], "piston", 98, w["piston"]["id"]), 409, "STAGE_DISABLED")
    ok(work(boss, b["id"], "dazmol", 98, w["dazmol"]["id"]), 201)
    up2 = make_worker(boss, 1, "upakovka", "Ikkinchi upakovkachi")
    ok(work(boss, b["id"], "upakovka", 30, w["upakovka"]["id"], extra=[{"worker_id": up2["id"], "qty": 20}]), 201)
    assert ok(boss.get("/stock", filial_id=1))[0]["qty"] == 50  # bir so'rovda 2 hodim — ikkalasi ham omborga
    d = ok(boss.get(f"/batches/{b['id']}"))
    st = stages_of(d)
    assert "piston" not in st and st["upakovka"]["waiting"] == 48 and d["status"] == "open"
    ok(work(boss, b["id"], "upakovka", 48, w["upakovka"]["id"]), 201)
    d = ok(boss.get(f"/batches/{b['id']}"))
    assert d["status"] == "done"
    assert all(s["waiting"] in (0, None) for s in d["stages"])
    stock = ok(boss.get("/stock", filial_id=1))
    assert stock == [{"filial_id": 1, "model_id": m["id"], "model_name": "Futbolka", "qty": 98}]
    moves = ok(boss.get("/stock/moves", reason="production"))
    assert moves["total"] == 3 and sum(x["qty_delta"] for x in moves["items"]) == 98


def test_qty_rules(boss, shop):
    b, w, m = shop["batch"], shop["w"], shop["model"]
    err(work(boss, b["id"], "bichuv", 10, w["bichuv"]["id"]), 422, "VALIDATION_ERROR")  # model_id kerak
    err(work(boss, b["id"], "overlok", 1, w["overlok"]["id"]), 409, "STAGE_QTY_EXCEEDED")
    ok(work(boss, b["id"], "bichuv", 10, w["bichuv"]["id"], m["id"]), 201)
    e = err(work(boss, b["id"], "tikuv", 1, w["tikuv"]["id"]), 409, "STAGE_QTY_EXCEEDED")  # overlok o'tkazildi
    assert e["details"]["available"] == 0
    e = err(work(boss, b["id"], "overlok", 11, w["overlok"]["id"]), 409, "STAGE_QTY_EXCEEDED")
    assert e["details"] == {"stage": "overlok", "available": 10, "requested": 11}
    ok(work(boss, b["id"], "overlok", 10, w["overlok"]["id"]), 201)
    err(boss.post(f"/batches/{b['id']}/defects", {"stage": "tikuv", "qty": 11, "note": "x", "date": d0()}), 409,
        "STAGE_QTY_EXCEEDED")
    err(boss.post(f"/batches/{b['id']}/defects", {"stage": "bichuv", "qty": 1, "note": "x", "date": d0()}), 422)
    other = ok(boss.post("/models", {"name": "Boshqa"}), 201)
    err(work(boss, b["id"], "bichuv", 1, w["bichuv"]["id"], other["id"]), 409, "MODEL_LOCKED")


def test_worker_checks(boss, shop):
    b, m = shop["batch"], shop["model"]
    w2 = make_worker(boss, 2, "bichuv")
    err(work(boss, b["id"], "bichuv", 5, w2["id"], m["id"]), 422)
    fired = make_worker(boss, 1, "bichuv", "Ketgan")
    ok(boss.patch(f"/workers/{fired['id']}", {"is_active": False}))
    e = err(work(boss, b["id"], "bichuv", 5, fired["id"], m["id"]), 422)
    assert "bo'shagan" in e["message"]


def test_rate_snapshot_and_formula(boss):
    """stavka = bo'lim narxi + shu bo'limning qo'shimcha xizmati (+ DTF bichuvda).
    TZ misoli: tikuv 2 000 + 300 = 2 300; 50 dona = 115 000. Qo'shimcha xizmat faqat kiritilgan bo'limlarda."""
    raw = make_raw(boss, kg="10")
    m = make_model(boss, "DTF model", dtf=1500, extras={"tikuv": 300, "dazmol": 100})
    stages = {s["stage"]: s for s in m["stages"]}
    assert stages["bichuv"]["rate_uzs"] == 800 + 1500
    assert stages["tikuv"]["extra_uzs"] == 300 and stages["tikuv"]["rate_uzs"] == 2300
    assert stages["dazmol"]["rate_uzs"] == 400 + 100
    assert stages["overlok"]["rate_uzs"] == 700 and stages["upakovka"]["rate_uzs"] == 300
    wb, wo, wt = make_worker(boss, 1, "bichuv"), make_worker(boss, 1, "overlok"), make_worker(boss, 1, "tikuv")
    b = ok(boss.post("/batches", {"filial_id": 1, "materials": [{"raw_material_id": raw["id"], "kg": "5"}]}), 201)
    ok(work(boss, b["id"], "bichuv", 100, wb["id"], m["id"]), 201)
    ok(work(boss, b["id"], "overlok", 100, wo["id"]), 201)
    first = ok(work(boss, b["id"], "tikuv", 50, wt["id"]), 201)["works"][0]
    assert first["rate_uzs"] == 2300 and first["amount_uzs"] == 115000
    upd = ok(boss.patch(f"/models/{m['id']}",
                        {"stages": [{"stage": "tikuv", "enabled": True, "price_uzs": 3000, "extra_uzs": 500}]}))
    assert {s["stage"]: s for s in upd["stages"]}["tikuv"]["rate_uzs"] == 3500
    second = ok(work(boss, b["id"], "tikuv", 10, wt["id"]), 201)["works"][0]
    assert second["rate_uzs"] == 3500
    old = ok(boss.get("/stage-works", worker_id=wt["id"]))["items"]
    by_id = {x["id"]: x for x in old}
    assert by_id[first["id"]]["amount_uzs"] == 115000  # eski ish haqi o'zgarmadi


def test_edit_and_delete_rules(boss, shop):
    b, w, m = shop["batch"], shop["w"], shop["model"]
    bich = ok(work(boss, b["id"], "bichuv", 50, w["bichuv"]["id"], m["id"]), 201)["works"][0]
    ov = ok(work(boss, b["id"], "overlok", 40, w["overlok"]["id"]), 201)["works"][0]
    err(boss.patch(f"/stage-works/{bich['id']}", {"qty": 39}), 409, "STAGE_QTY_EXCEEDED")
    err(boss.delete(f"/stage-works/{bich['id']}"), 409, "STAGE_QTY_EXCEEDED")
    e = ok(boss.patch(f"/stage-works/{bich['id']}", {"qty": 45}))
    assert e["amount_uzs"] == 45 * bich["rate_uzs"]
    err(boss.patch(f"/stage-works/{ov['id']}", {"qty": 46}), 409, "STAGE_QTY_EXCEEDED")
    ok(boss.delete(f"/stage-works/{ov['id']}"))
    assert stages_of(ok(boss.get(f"/batches/{b['id']}")))["overlok"]["waiting"] == 45


def test_upakovka_edit_changes_stock(boss, staff):
    raw = make_raw(boss, kg="10")
    m = make_model(boss, "Oddiy", disabled=("overlok", "tikuv", "raspa", "chistka", "piston", "dazmol"))
    wb, wu = make_worker(boss, 1, "bichuv"), make_worker(boss, 1, "upakovka")
    b = ok(boss.post("/batches", {"filial_id": 1, "materials": [{"raw_material_id": raw["id"], "kg": "1"}]}), 201)
    ok(work(boss, b["id"], "bichuv", 20, wb["id"], m["id"]), 201)
    up = ok(work(boss, b["id"], "upakovka", 20, wu["id"]), 201)["works"][0]
    ok(boss.patch(f"/stage-works/{up['id']}", {"qty": 15}))
    assert ok(boss.get("/stock", filial_id=1))[0]["qty"] == 15
    ok(staff["seller"].put(f"/seller/prices/{m['id']}", {"price": "1000"}))
    c = ok(staff["seller"].post("/clients", {"full_name": "M"}), 201)
    ok(staff["seller"].post("/sales", {"client_id": c["id"], "date": d0(),
                                       "items": [{"model_id": m["id"], "qty": 10}]}), 201)
    e = err(boss.delete(f"/stage-works/{up['id']}"), 409, "INSUFFICIENT_STOCK")
    assert e["message"].endswith("Qoldiq yetarli emas: 5 dona bor, 15 dona so'raldi")
    ok(boss.patch(f"/stage-works/{up['id']}", {"qty": 12}))
    assert ok(boss.get("/stock", filial_id=1))[0]["qty"] == 2


def test_defects_and_status(boss, shop):
    b, w, m = shop["batch"], shop["w"], shop["model"]
    ok(work(boss, b["id"], "bichuv", 5, w["bichuv"]["id"], m["id"]), 201)
    ok(work(boss, b["id"], "overlok", 5, w["overlok"]["id"]), 201)
    d = ok(boss.post(f"/batches/{b['id']}/defects", {"stage": "tikuv", "qty": 5, "note": "Yirtiq", "date": d0()}),
           201)
    det = ok(boss.get(f"/batches/{b['id']}"))
    assert det["status"] == "done" and det["defects"][0]["note"] == "Yirtiq"
    ok(boss.delete(f"/defects/{d['id']}"))
    assert ok(boss.get(f"/batches/{b['id']}"))["status"] == "open"


def test_model_change_and_lock(boss, shop):
    b, w, m = shop["batch"], shop["w"], shop["model"]
    m2 = make_model(boss, "Boshqa", prices={**{s: 100 for s in ST}, "bichuv": 999})
    ok(work(boss, b["id"], "bichuv", 10, w["bichuv"]["id"], m["id"]), 201)
    p = ok(boss.patch(f"/batches/{b['id']}", {"model_id": m2["id"]}))
    assert p["model_id"] == m2["id"] and p["works"][0]["rate_uzs"] == 999 and p["works"][0]["amount_uzs"] == 9990
    ok(work(boss, b["id"], "overlok", 1, w["overlok"]["id"]), 201)
    err(boss.patch(f"/batches/{b['id']}", {"model_id": m["id"]}), 409, "MODEL_LOCKED")
    # ish yozilgan modelda bosqichni o'chirib/yoqib bo'lmaydi, narxni o'zgartirsa bo'ladi
    err(boss.patch(f"/models/{m2['id']}", {"stages": [{"stage": "raspa", "enabled": False, "price_uzs": 100}]}),
        409, "MODEL_LOCKED")
    ok(boss.patch(f"/models/{m2['id']}", {"stages": [{"stage": "raspa", "enabled": True, "price_uzs": 150}]}))
    err(boss.patch(f"/models/{m2['id']}", {"stages": [{"stage": "bichuv", "enabled": False}]}), 422)
    r = ok(boss.delete(f"/models/{m2['id']}"))
    assert r["deactivated"] is True and r["deleted"] is False
    fresh = make_model(boss, "Yangi")
    assert ok(boss.delete(f"/models/{fresh['id']}"))["deleted"] is True
    err(boss.get(f"/models/{fresh['id']}"), 404)


def test_batch_delete(boss, shop):
    b, w, m, raw = shop["batch"], shop["w"], shop["model"], shop["raw"]
    b2 = ok(boss.post("/batches", {"filial_id": 1, "materials": [{"raw_material_id": raw["id"], "kg": "20.5"}]}), 201)
    assert b2["code"] == "P1-00002"
    assert ok(boss.get(f"/raw-materials/{raw['id']}"))["remaining_kg"] == "49.500"
    ok(boss.delete(f"/batches/{b2['id']}"))
    assert ok(boss.get(f"/raw-materials/{raw['id']}"))["remaining_kg"] == "70.000"
    ok(work(boss, b["id"], "bichuv", 1, w["bichuv"]["id"], m["id"]), 201)
    err(boss.delete(f"/batches/{b['id']}"), 409, "HAS_DEPENDENTS")
    b3 = ok(boss.post("/batches", {"filial_id": 1, "materials": [{"raw_material_id": raw["id"], "kg": "1"}]}), 201)
    assert b3["code"] == "P1-00003"  # o'chirilgan raqam qayta ishlatilmaydi


def test_insufficient_message(boss):
    raw = make_raw(boss, kg="12.5")
    e = err(boss.post("/batches", {"filial_id": 1, "materials": [{"raw_material_id": raw["id"], "kg": "15"}]}), 409,
            "INSUFFICIENT_STOCK")
    assert e["message"] == "Qoldiq yetarli emas: 12,5 kg bor, 15 kg so'raldi"
    assert e["details"]["available"] == "12.500" and e["details"]["requested"] == "15.000"
    raw2 = make_raw(boss, filial_id=2, kg="5")
    err(boss.post("/batches", {"filial_id": 1, "materials": [{"raw_material_id": raw2["id"], "kg": "1"}]}), 422)


def test_batch_list_progress(boss, shop):
    b, w, m = shop["batch"], shop["w"], shop["model"]
    ok(work(boss, b["id"], "bichuv", 30, w["bichuv"]["id"], m["id"]), 201)
    ok(work(boss, b["id"], "overlok", 20, w["overlok"]["id"]), 201)
    item = ok(boss.get("/batches"))["items"][0]
    prog = {p["stage"]: p for p in item["progress"]}
    assert "piston" not in prog  # pistonsiz model
    assert prog["bichuv"] == {"stage": "bichuv", "done": 30, "brak": 0, "waiting": None}
    assert prog["overlok"]["waiting"] == 10 and prog["tikuv"]["waiting"] == 20


def test_batch_filters(boss, shop):
    ok(boss.post("/batches", {"filial_id": 1, "materials": [{"raw_material_id": shop["raw"]["id"], "kg": "1"}]}), 201)
    assert ok(boss.get("/batches", status="open"))["total"] == 2
    assert ok(boss.get("/batches", q="00002"))["total"] == 1
    assert ok(boss.get("/batches", filial_id=2))["total"] == 0


# ---------- parallel test: bir lotdan bir vaqtda 2 ta so'rov ----------
@pytest.fixture
def live_server():
    config = uvicorn.Config(app, host="127.0.0.1", port=8765, log_level="warning")
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield "http://127.0.0.1:8765/api/v1"
    server.should_exit = True
    t.join(timeout=5)


def test_parallel_batches_do_not_overdraw(boss, live_server):
    raw = make_raw(boss, kg="100")
    results = []
    barrier = threading.Barrier(4)

    def go():
        with httpx.Client(timeout=30) as c:
            barrier.wait()
            r = c.post(f"{live_server}/batches",
                       json={"filial_id": 1, "materials": [{"raw_material_id": raw["id"], "kg": "40"}]},
                       headers={"Authorization": f"Bearer {boss.token}", "Idempotency-Key": str(uuid.uuid4())})
            results.append(r.status_code)

    threads = [threading.Thread(target=go) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [201, 201, 409, 409], results
    assert ok(boss.get(f"/raw-materials/{raw['id']}"))["remaining_kg"] == "20.000"
    codes = [b["code"] for b in ok(boss.get("/batches"))["items"]]
    assert sorted(codes) == ["P1-00001", "P1-00002"]


def test_parallel_stage_works(boss, live_server):
    raw = make_raw(boss, kg="10")
    m = make_model(boss)
    wb, wo = make_worker(boss, 1, "bichuv"), make_worker(boss, 1, "overlok")
    b = ok(boss.post("/batches", {"filial_id": 1, "materials": [{"raw_material_id": raw["id"], "kg": "1"}]}), 201)
    ok(work(boss, b["id"], "bichuv", 10, wb["id"], m["id"]), 201)
    results = []
    barrier = threading.Barrier(3)

    def go():
        with httpx.Client(timeout=30) as c:
            barrier.wait()
            r = c.post(f"{live_server}/batches/{b['id']}/stage-works",
                       json={"stage": "overlok", "date": d0(), "entries": [{"worker_id": wo["id"], "qty": 6}]},
                       headers={"Authorization": f"Bearer {boss.token}", "Idempotency-Key": str(uuid.uuid4())})
            results.append(r.status_code)

    threads = [threading.Thread(target=go) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [201, 409, 409], results
    assert stages_of(ok(boss.get(f"/batches/{b['id']}")))["overlok"]["done"] == 6
