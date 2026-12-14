"""Statistika tezligi: bir yillik ma'lumot bilan har bir hisobot 2 soniyadan oshmasligi kerak.

Faqat TEST bazasida ishlaydi (TEST_DB_NAME). Ishga tushirish:
    python scripts/perf_check.py
"""
import os
import random
import sys
import time
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
env = dotenv_values(ROOT / ".env")
os.environ["DB_NAME"] = env["TEST_DB_NAME"]
os.environ["BCRYPT_ROUNDS"] = "4"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import insert, text  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    STAGES,
    Advance,
    Batch,
    BatchMaterial,
    Client,
    Expense,
    Model,
    ModelStage,
    RawMaterial,
    Sale,
    SaleItem,
    SaleItemLot,
    StageDefect,
    StageWork,
    StockBalance,
    Worker,
)
from app.seed import seed  # noqa: E402

assert engine.url.database.endswith("_test")
random.seed(1)
START = date.today() - timedelta(days=365)
NOW = date.today()


def days(n):
    return START + timedelta(days=n)


def build():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed(db, "900000000", "PerfParol123")
        models = []
        for i in range(40):
            m = Model(name=f"Model {i}", is_active=True)
            m.stages = [ModelStage(stage=s, enabled=True, price_uzs=500 + 100 * j, extra_uzs=100 if s == "tikuv" else 0) for j, s in enumerate(STAGES)]
            db.add(m)
            models.append(m)
        db.flush()
        workers = {}
        for f in (1, 2, 3):
            for s in STAGES:
                for k in range(5):
                    w = Worker(filial_id=f, full_name=f"H{f}-{s}-{k}", position=s, is_active=True)
                    db.add(w)
                    workers.setdefault((f, s), []).append(w)
        db.flush()
        clients = [Client(full_name=f"Mijoz {i}") for i in range(200)]
        db.add_all(clients)
        db.flush()
        raws, exps, batches = [], [], []
        for d in range(365):
            for f in (1, 2, 3):
                raws.append(dict(filial_id=f, name="Mato", weight_kg=Decimal("200"), remaining_kg=Decimal("50"),
                                 price_per_kg=Decimal("40000"), currency="UZS", total_uzs=8_000_000, date=days(d),
                                 rate_is_fallback=False))
                for _ in range(3):
                    exps.append(dict(filial_id=f, name=random.choice(["Ip", "Tugma", "Paket", "Svet"]),
                                     amount=Decimal(random.randint(10, 500) * 1000), currency="UZS",
                                     amount_uzs=random.randint(10, 500) * 1000, date=days(d), rate_is_fallback=False))
        db.execute(insert(RawMaterial), raws)
        db.execute(insert(Expense), exps)
        n = 0
        for d in range(0, 365):
            for f in (1, 2, 3):
                for _ in range(2):  # kuniga filialda 2 ta partiya → ~2 200 partiya
                    n += 1
                    batches.append(dict(code=f"P{f}-{n:05d}", seq=n, filial_id=f, model_id=random.choice(models).id,
                                        cut_qty=200, status="done" if d < 355 else "open"))
        db.execute(insert(Batch), batches)
        db.commit()
        rows = db.execute(text("SELECT id, filial_id, created_at FROM batches")).all()
        works, defects, mats = [], [], []
        for i, (bid, f, _) in enumerate(rows):
            d0 = days(min(364, i // 6))
            mats.append(dict(batch_id=bid, raw_material_id=1 + (i % len(raws)), kg=Decimal("50")))
            open_ = d0 >= days(355)
            for j, s in enumerate(STAGES):
                if open_ and j > 4:
                    break
                for w in random.sample(workers[(f, s)], 2):
                    works.append(dict(batch_id=bid, stage=s, worker_id=w.id, qty=100, rate_uzs=600 + 100 * j,
                                      amount_uzs=100 * (600 + 100 * j), date=min(NOW, d0 + timedelta(days=j // 3))))
            defects.append(dict(batch_id=bid, stage="tikuv", qty=1, note="x", date=d0))
        for k in range(0, len(works), 5000):
            db.execute(insert(StageWork), works[k:k + 5000])
        db.execute(insert(StageDefect), defects)
        db.execute(insert(BatchMaterial), mats)
        sales, items = [], []
        for i in range(4000):
            sales.append(dict(client_id=random.choice(clients).id, date=days(random.randint(0, 364)),
                              total_uzs=0, status="active" if i % 20 else "cancelled"))
        db.execute(insert(Sale), sales)
        sids = [r[0] for r in db.execute(text("SELECT id FROM sales")).all()]
        for sid in sids:
            for _ in range(3):
                q = random.randint(1, 20)
                items.append(dict(sale_id=sid, model_id=random.choice(models).id, filial_id=random.choice((1, 2, 3)), qty=q, price=Decimal(85000),
                                  currency="UZS", price_uzs=85000, amount_uzs=85000 * q, rate_is_fallback=False))
        db.execute(insert(SaleItem), items)
        done = {}
        for bid, f, mid in db.execute(text("SELECT id, filial_id, model_id FROM batches WHERE status='done'")).all():
            done.setdefault((f, mid), []).append(bid)
        lots = []
        for iid, f, mid, q in db.execute(text("SELECT id, filial_id, model_id, qty FROM sale_items")).all():
            if (f, mid) in done:
                lots.append(dict(sale_item_id=iid, batch_id=random.choice(done[(f, mid)]), qty=q))
        db.execute(insert(SaleItemLot), lots)
        db.execute(text("UPDATE sales s SET total_uzs = (SELECT SUM(amount_uzs) FROM sale_items WHERE sale_id=s.id)"))
        adv = [dict(worker_id=w.id, amount_uzs=200000, date=days(d)) for ws in workers.values() for w in ws
               for d in range(0, 365, 15)]
        db.execute(insert(Advance), adv)
        for m in models:
            for f in (1, 2, 3):
                db.add(StockBalance(location="filial", filial_id=f, loc_key=f"F{f}", model_id=m.id, qty=50))
        db.commit()
        print(f"Ma'lumot: {len(rows)} partiya, {len(works)} bosqich yozuvi, {len(sids)} sotuv, {len(items)} qator, "
              f"{len(exps)} xarajat, {len(raws)} lot, {len(adv)} avans")


def measure():
    c = TestClient(app)
    tok = c.post("/api/v1/auth/login", json={"phone": "900000000", "password": "PerfParol123"}).json()["access"]
    h = {"Authorization": f"Bearer {tok}"}
    p = {"from": START.isoformat(), "to": NOW.isoformat()}
    month = NOW.strftime("%Y-%m")
    checks = [("/stats/overview", p), ("/stats/production", p), ("/stats/workers", p), ("/stats/stock", {}),
              ("/stats/sales", p), ("/stats/finance", p), ("/stats/profit", p), ("/stats/batch-costs", {}), ("/payroll", {"month": month}),
              ("/stats/overview", {**p, "filial_id": 2}), ("/stats/sales", {**p, "filial_id": 2}),
              ("/sales", {**p, "limit": 50}), ("/seller/stock", {}),
              ("/activity", {"limit": 50})]
    worst = 0.0
    for path, params in checks:
        c.get(f"/api/v1{path}", params=params, headers=h)  # isitish
        t = time.perf_counter()
        r = c.get(f"/api/v1{path}", params=params, headers=h)
        dt = time.perf_counter() - t
        worst = max(worst, dt)
        print(f"  {path:22} {r.status_code}  {dt:.3f} s")
        assert r.status_code == 200, r.text
    print(f"Eng sekini: {worst:.3f} s  ->  {'OK' if worst < 2 else 'SEKIN!'}")


if __name__ == "__main__":
    t = time.perf_counter()
    build()
    print(f"Yozildi: {time.perf_counter() - t:.1f} s")
    measure()
