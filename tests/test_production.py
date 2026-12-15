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
    assert stock == [{"filial_id": 1, "model_id": m["id"], "model_name": "Futbolka", "color": None, "qty": 98}]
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
    assert prog["bichuv"] == {"stage": "bichuv", "done": 30, "brak": 0, "in_process": 0, "waiting": None}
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


def route(api, batch_id, stage, qty, worker_id, nxt, model_id=None):
    body = {"stage": stage, "date": d0(), "next_stage": nxt, "entries": [{"worker_id": worker_id, "qty": qty}]}
    if model_id:
        body["model_id"] = model_id
    return api.post(f"/batches/{batch_id}/stage-works", body)


def test_free_routing_and_split(boss, shop):
    """Har topshirishda keyingi bo'lim tanlanadi; ish bo'linib turli bo'limlarga ketadi, tartib erkin."""
    b, w, m = shop["batch"], shop["w"], shop["model"]
    ok(route(boss, b["id"], "bichuv", 100, w["bichuv"]["id"], "overlok", m["id"]), 201)
    # overlokdan 60 tasi raspaga, 40 tasi to'g'ridan-to'g'ri chistkaga
    ok(route(boss, b["id"], "overlok", 60, w["overlok"]["id"], "raspa"), 201)
    ok(route(boss, b["id"], "overlok", 40, w["overlok"]["id"], "chistka"), 201)
    st = stages_of(ok(boss.get(f"/batches/{b['id']}")))
    assert st["overlok"]["waiting"] == 0 and st["raspa"]["waiting"] == 60 and st["chistka"]["waiting"] == 40
    assert st["tikuv"]["waiting"] == 0 and st["raspa"]["received"] == 60
    # raspadan keyin tikuvga (orqaga qaytish ham mumkin), tikuvdan chistkaga
    ok(route(boss, b["id"], "raspa", 60, w["raspa"]["id"], "tikuv"), 201)
    ok(route(boss, b["id"], "tikuv", 60, w["tikuv"]["id"], "chistka"), 201)
    st = stages_of(ok(boss.get(f"/batches/{b['id']}")))
    assert st["chistka"]["waiting"] == 100 and st["chistka"]["received"] == 100
    err(work(boss, b["id"], "chistka", 101, w["chistka"]["id"]), 409, "STAGE_QTY_EXCEEDED")
    err(route(boss, b["id"], "chistka", 10, w["chistka"]["id"], "piston"), 409, "STAGE_DISABLED")
    err(route(boss, b["id"], "chistka", 10, w["chistka"]["id"], "bichuv"), 422)
    ok(route(boss, b["id"], "chistka", 100, w["chistka"]["id"], "upakovka"), 201)
    err(route(boss, b["id"], "upakovka", 10, w["upakovka"]["id"], "dazmol"), 422)
    st = stages_of(ok(boss.get(f"/batches/{b['id']}")))
    assert st["dazmol"]["waiting"] == 0 and st["upakovka"]["waiting"] == 100
    ok(work(boss, b["id"], "upakovka", 100, w["upakovka"]["id"]), 201)
    d = ok(boss.get(f"/batches/{b['id']}"))
    assert d["status"] == "done" and ok(boss.get("/stock", filial_id=1))[0]["qty"] == 100
    nexts = {(x["stage"], x["qty"]): x["next_stage"] for x in d["works"]}
    assert nexts[("overlok", 60)] == "raspa" and nexts[("upakovka", 100)] is None


def test_routing_edit_and_delete(boss, shop):
    b, w, m = shop["batch"], shop["w"], shop["model"]
    ok(work(boss, b["id"], "bichuv", 50, w["bichuv"]["id"], m["id"]), 201)
    r = ok(route(boss, b["id"], "overlok", 50, w["overlok"]["id"], "chistka"), 201)
    wid = r["works"][0]["id"]
    ok(work(boss, b["id"], "chistka", 20, w["chistka"]["id"]), 201)
    # chistkada 20 tasi bajarilgan: yo'nalishni o'zgartirib bo'lmaydi (chistkaga kelgan 0 bo'lib qoladi)
    err(boss.patch(f"/stage-works/{wid}", {"next_stage": "tikuv"}), 409, "STAGE_QTY_EXCEEDED")
    err(boss.patch(f"/stage-works/{wid}", {"qty": 10}), 409, "STAGE_QTY_EXCEEDED")
    ok(boss.patch(f"/stage-works/{wid}", {"qty": 30}))
    st = stages_of(ok(boss.get(f"/batches/{b['id']}")))
    assert st["chistka"]["waiting"] == 10 and st["overlok"]["waiting"] == 20
    err(boss.delete(f"/stage-works/{wid}"), 409, "STAGE_QTY_EXCEEDED")


def test_old_records_follow_model_order(boss, shop):
    """next_stage berilmasa — modeldagi tartib bo'yicha keyingi yoqilgan bo'lim (eski ilovalar ham ishlaydi)."""
    b, w, m = shop["batch"], shop["w"], shop["model"]
    ok(work(boss, b["id"], "bichuv", 10, w["bichuv"]["id"], m["id"]), 201)
    r = ok(work(boss, b["id"], "overlok", 10, w["overlok"]["id"]), 201)
    assert r["works"][0]["next_stage"] == "tikuv"
    assert stages_of(r["batch"])["tikuv"]["waiting"] == 10


def test_in_process_three_states(boss, shop):
    """Bo'limda: Berildi → Jarayonda (hodimda) → Bajarildi."""
    b, w, m = shop["batch"], shop["w"], shop["model"]
    ok(work(boss, b["id"], "bichuv", 100, w["bichuv"]["id"], m["id"]), 201)
    second = make_worker(boss, 1, "overlok", "Ikkinchi overlokchi")
    d = ok(boss.post(f"/batches/{b['id']}/takes", {"stage": "overlok", "date": d0(), "entries": [
        {"worker_id": w["overlok"]["id"], "qty": 30}, {"worker_id": second["id"], "qty": 20}]}), 201)
    st = stages_of(d)["overlok"]
    assert (st["received"], st["in_process"], st["done"], st["waiting"]) == (100, 50, 0, 50)
    assert {x["worker_name"]: x["qty"] for x in st["in_process_by"]} == {"Overlok ishchi": 30,
                                                                         "Ikkinchi overlokchi": 20}
    err(boss.post(f"/batches/{b['id']}/takes", {"stage": "overlok", "date": d0(), "entries": [
        {"worker_id": second["id"], "qty": 51}]}), 409, "STAGE_QTY_EXCEEDED")
    err(boss.post(f"/batches/{b['id']}/takes", {"stage": "bichuv", "date": d0(), "entries": [
        {"worker_id": w["bichuv"]["id"], "qty": 1}]}), 422)
    # hodim bajardi: avval o'zidagi jarayondagi ishdan ayriladi
    r = ok(work(boss, b["id"], "overlok", 25, w["overlok"]["id"]), 201)
    st = stages_of(r["batch"])["overlok"]
    assert (st["in_process"], st["done"], st["waiting"]) == (25, 25, 50)
    # o'zida 5 ta + kutayotgan 50 ta = ko'pi bilan 55
    err(work(boss, b["id"], "overlok", 56, w["overlok"]["id"]), 409, "STAGE_QTY_EXCEEDED")
    ok(work(boss, b["id"], "overlok", 55, w["overlok"]["id"]), 201)
    d = ok(boss.get(f"/batches/{b['id']}"))
    st = stages_of(d)["overlok"]
    assert (st["in_process"], st["done"], st["waiting"]) == (20, 80, 0)
    lst = ok(boss.get("/batches", filial_id=1))["items"][0]["progress"]
    assert next(p for p in lst if p["stage"] == "overlok")["in_process"] == 20
    # ikkinchisining olgani bekor qilinadi — yana kutmoqda
    tid = next(t["id"] for t in d["takes"] if t["worker_id"] == second["id"])
    ok(boss.delete(f"/takes/{tid}"))
    st = stages_of(ok(boss.get(f"/batches/{b['id']}")))["overlok"]
    assert (st["in_process"], st["waiting"]) == (0, 20)


def test_worker_centric_flow(boss, shop):
    """Bo'lim → hodim: bichuvchiga mato+model, boshqalarga model+dona; bugungi Berildi/Jarayonda/Bajarildi."""
    w, m, raw = shop["w"], shop["model"], shop["raw"]
    cutter = w["bichuv"]["id"]
    b = ok(boss.post("/batches", {"filial_id": 1, "model_id": m["id"], "worker_id": cutter,
                                  "materials": [{"raw_material_id": raw["id"], "kg": "20"}]}), 201)
    err(boss.post("/batches", {"filial_id": 1, "model_id": m["id"], "worker_id": w["tikuv"]["id"],
                               "materials": [{"raw_material_id": raw["id"], "kg": "1"}]}), 422)
    row = ok(boss.get("/production/stages/bichuv/workers", filial_id=1))
    me = next(r for r in row if r["worker_id"] == cutter)
    assert (me["given"], me["given_kg"], me["in_process"], me["done"]) == (1, "20.000", 0, 0)
    assert me["cut_jobs"][0]["batch_id"] == b["id"] and me["cut_jobs"][0]["model_name"] == "Futbolka"
    assert me["cut_jobs"][0]["started"] is False
    ok(boss.post("/production/start", {"stage": "bichuv", "worker_id": cutter, "batch_id": b["id"], "date": d0()}),
       201)
    me = next(r for r in ok(boss.get("/production/stages/bichuv/workers", filial_id=1)) if r["worker_id"] == cutter)
    assert (me["given"], me["in_process"]) == (0, 1) and me["cut_jobs"][0]["started"] is True
    st = {s["stage"]: s for s in ok(boss.get("/production/stages", filial_id=1))}
    assert (st["bichuv"]["given"], st["bichuv"]["in_process"]) == (0, 1)
    ok(route(boss, b["id"], "bichuv", 80, cutter, "overlok"), 201)
    me = next(r for r in ok(boss.get("/production/stages/bichuv/workers", filial_id=1)) if r["worker_id"] == cutter)
    assert (me["in_process"], me["done"]) == (0, 80)
    # ikkinchi ish ham (eskisidan boshlab taqsimlanadi)
    b2 = shop["batch"]
    ok(work(boss, b2["id"], "bichuv", 30, cutter, m["id"]), 201)
    assert ok(boss.get("/production/stages/overlok/waiting", filial_id=1)) == [
        {"model_id": m["id"], "model_name": "Futbolka", "color": None, "qty": 110}]
    ov = w["overlok"]["id"]
    r = ok(boss.post("/production/give", {"stage": "overlok", "worker_id": ov, "model_id": m["id"], "qty": 100,
                                          "date": d0()}), 201)
    assert len(r["batches"]) == 2
    err(boss.post("/production/give", {"stage": "overlok", "worker_id": ov, "model_id": m["id"], "qty": 11,
                                       "date": d0()}), 409, "STAGE_QTY_EXCEEDED")
    err(boss.post("/production/give", {"stage": "overlok", "worker_id": w["tikuv"]["id"], "model_id": m["id"],
                                       "qty": 1, "date": d0()}), 422)
    me = next(r for r in ok(boss.get("/production/stages/overlok/workers", filial_id=1)) if r["worker_id"] == ov)
    assert (me["given"], me["in_process"], me["done"]) == (100, 0, 0)
    assert me["given_by_model"][0]["qty"] == 100
    # berilgan ishni jarayonga o'tkazish
    ok(boss.post("/production/start", {"stage": "overlok", "worker_id": ov, "model_id": m["id"], "qty": 60,
                                       "date": d0()}), 201)
    err(boss.post("/production/start", {"stage": "overlok", "worker_id": ov, "model_id": m["id"], "qty": 41,
                                        "date": d0()}), 409, "STAGE_QTY_EXCEEDED")
    me = next(r for r in ok(boss.get("/production/stages/overlok/workers", filial_id=1)) if r["worker_id"] == ov)
    assert (me["given"], me["in_process"], me["done"]) == (40, 60, 0)
    assert me["in_process_by_model"][0]["qty"] == 60
    # bajarildi: avval jarayondagidan (60), keyin berilgandan (30)
    ok(boss.post("/production/done", {"stage": "overlok", "worker_id": ov, "model_id": m["id"], "qty": 90,
                                      "date": d0(), "next_stage": "chistka"}), 201)
    me = next(r for r in ok(boss.get("/production/stages/overlok/workers", filial_id=1)) if r["worker_id"] == ov)
    assert (me["given"], me["in_process"], me["done"]) == (10, 0, 90)
    st = {s["stage"]: s for s in ok(boss.get("/production/stages", filial_id=1))}
    assert (st["overlok"]["waiting"], st["overlok"]["given"], st["overlok"]["in_process"]) == (10, 10, 0)
    assert st["overlok"]["done_today"] == 90
    # yana 5 tasini jarayonga — keyin 5 berilgan, 5 jarayonda
    ok(boss.post("/production/start", {"stage": "overlok", "worker_id": ov, "model_id": m["id"], "qty": 5,
                                       "date": d0()}), 201)
    me = next(r for r in ok(boss.get("/production/stages/overlok/workers", filial_id=1)) if r["worker_id"] == ov)
    assert (me["given"], me["in_process"]) == (5, 5)
    assert st["chistka"]["waiting"] == 90 and st["tikuv"]["waiting"] == 0
    # 10 jarayonda + 10 kutmoqda = 20 dan oshmaydi
    err(boss.post("/production/done", {"stage": "overlok", "worker_id": ov, "model_id": m["id"], "qty": 21,
                                       "date": d0(), "next_stage": "chistka"}), 409, "STAGE_QTY_EXCEEDED")
    up = w["upakovka"]["id"]
    ok(boss.post("/production/done", {"stage": "chistka", "worker_id": w["chistka"]["id"], "model_id": m["id"],
                                      "qty": 90, "date": d0(), "next_stage": "upakovka"}), 201)
    ok(boss.post("/production/done", {"stage": "upakovka", "worker_id": up, "model_id": m["id"], "qty": 90,
                                      "date": d0()}), 201)
    assert ok(boss.get("/stock", filial_id=1))[0]["qty"] == 90


def test_done_without_give_then_give(boss, shop):
    """To'g'ridan-to'g'ri «Bajarildi» (berilmasdan) — keyin berilgan ish hodimda to'g'ri ko'rinadi."""
    w, m = shop["w"], shop["model"]
    b = shop["batch"]
    ok(route(boss, b["id"], "bichuv", 50, w["bichuv"]["id"], "overlok", m["id"]), 201)
    ov = w["overlok"]["id"]
    ok(boss.post("/production/done", {"stage": "overlok", "worker_id": ov, "model_id": m["id"], "qty": 20,
                                      "date": d0(), "next_stage": "chistka"}), 201)
    ok(boss.post("/production/give", {"stage": "overlok", "worker_id": ov, "model_id": m["id"], "qty": 10,
                                      "date": d0()}), 201)
    me = next(r for r in ok(boss.get("/production/stages/overlok/workers", filial_id=1)) if r["worker_id"] == ov)
    assert (me["given"], me["in_process"], me["done"]) == (10, 0, 20)
    ok(boss.post("/production/start", {"stage": "overlok", "worker_id": ov, "model_id": m["id"], "qty": 10,
                                       "date": d0()}), 201)
    me = next(r for r in ok(boss.get("/production/stages/overlok/workers", filial_id=1)) if r["worker_id"] == ov)
    assert (me["given"], me["in_process"]) == (0, 10)
    st = {s["stage"]: s for s in ok(boss.get("/production/stages", filial_id=1))}
    assert st["overlok"]["waiting"] == 20
