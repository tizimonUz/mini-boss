"""Ishlab turgan serverdagi BARCHA API yo'llariga haqiqiy HTTP so'rov yuboradi (to'liq ish jarayoni bo'yicha)
va OpenAPI'dagi har bir (metod, yo'l) qamrab olinganini tekshiradi.

    python scripts/api_smoke.py http://127.0.0.1:8000 BOSS_TELEFON PAROL

Ma'lumot yaratadi — faqat test/staging bazasida ishlating.
"""
import io
import re
import sys
import uuid
from datetime import date

import httpx
from PIL import Image

BASE = sys.argv[1].rstrip("/")
API = BASE + "/api/v1"
BOSS_LOGIN, BOSS_PASSWORD = sys.argv[2], sys.argv[3]
TODAY = date.today().isoformat()
MONTH = TODAY[:7]
RUN = uuid.uuid4().hex[:6]

c = httpx.Client(timeout=30)
results: list[tuple[str, str, int, int, str]] = []
covered: set[tuple[str, str]] = set()


def call(method: str, path: str, token: str | None = None, expect: int = 200, json=None, params=None, files=None,
         label: str = ""):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if method == "POST":
        headers["Idempotency-Key"] = str(uuid.uuid4())
    r = c.request(method, API + path, headers=headers, json=json, params=params, files=files)
    tmpl = re.sub(r"/\d+(?=/|$)", "/{id}", path)
    covered.add((method, tmpl))
    note = ""
    if r.status_code != expect:
        note = r.text[:200]
    results.append((method, path + (f" [{label}]" if label else ""), expect, r.status_code, note))
    try:
        return r.json()
    except ValueError:
        return None


def login(lg, pw):
    return call("POST", "/auth/login", json={"phone": lg, "password": pw}, label=lg)


# ---------- 1. Kirish ----------
call("GET", "/health")
t = login(BOSS_LOGIN, BOSS_PASSWORD)
boss, boss_refresh = t["access"], t["refresh"]
call("GET", "/me", boss)
call("GET", "/filials", boss)
call("GET", "/currency-rates", boss, params={"date": TODAY}, label="bugungi kurs")
r2 = call("POST", "/auth/refresh", json={"refresh": boss_refresh})
boss = r2["access"]

# ---------- 2. Foydalanuvchilar ----------
tok = {}
roles = {"head": ("head_manager", 1), "asst2": ("assistant_manager", 2), "store": ("storekeeper", 1),
         "seller": ("seller", None)}
uid = {}
_base = 930000000 + int(RUN, 16) % 60000 * 10
phones = {n: str(_base + i) for i, n in enumerate(roles)}
for name, (role, fid) in roles.items():
    u = call("POST", "/users", boss, 201, json={"full_name": f"{name.title()} {RUN}", "phone": phones[name],
                                                  "password": "Parol1234", "role": role, "filial_id": fid},
             label=role)
    uid[name] = u["id"]
call("GET", "/users", boss)
call("GET", f"/users/{uid['head']}", boss)
call("PATCH", f"/users/{uid['head']}", boss, json={"full_name": f"Bosh manager {RUN}"})
call("POST", f"/users/{uid['head']}/reset-password", boss, json={"password": "Yangi12345"})
tok["head"] = login(phones["head"], "Yangi12345")["access"]
for name in ("asst2", "store", "seller"):
    tok[name] = login(phones[name], "Parol1234")["access"]

# ---------- 3. Hodimlar ----------
STAGES = ["bichuv", "overlok", "tikuv", "raspa", "chistka", "piston", "dazmol", "upakovka"]
w = {}
for s in STAGES:
    w[s] = call("POST", "/workers", tok["head"], 201, json={"filial_id": 1, "full_name": f"{s.title()}chi {RUN}",
                                                           "position": s}, label=s)["id"]
call("GET", "/workers", tok["head"], params={"filial_id": 1})
call("GET", f"/workers/{w['tikuv']}", tok["head"])
call("PATCH", f"/workers/{w['tikuv']}", tok["head"], json={"phone": "+998911112233"})

# ---------- 4. Xomashyo va xarajat ----------
raw = call("POST", "/raw-materials", tok["store"], 201, json={"filial_id": 1, "name": f"Futer {RUN}", "color": "qora",
                                                              "weight_kg": "100", "price_per_kg": "45000",
                                                              "currency": "UZS", "date": TODAY}, label="UZS")
raw_usd = call("POST", "/raw-materials", tok["store"], 201, json={"filial_id": 1, "name": f"Kulirka {RUN}",
                                                                  "weight_kg": "12.5", "price_per_kg": "4.20",
                                                                  "currency": "USD", "date": TODAY}, label="USD")
call("GET", "/raw-materials", tok["head"], params={"in_stock": "true"})
call("GET", f"/raw-materials/{raw['id']}", tok["store"])
call("PATCH", f"/raw-materials/{raw_usd['id']}", tok["store"], json={"note": "tahrir"})
call("DELETE", f"/raw-materials/{raw_usd['id']}", tok["store"])
exp = call("POST", "/expenses", tok["store"], 201, json={"filial_id": 1, "name": "Ip", "amount": "150000",
                                                         "date": TODAY})
exp2 = call("POST", "/expenses", tok["asst2"], 201, json={"filial_id": 2, "name": "Svet", "amount": "20",
                                                          "currency": "USD", "date": TODAY}, label="USD")
call("GET", "/expenses", boss)
call("GET", f"/expenses/{exp['id']}", tok["store"])
call("PATCH", f"/expenses/{exp['id']}", tok["store"], json={"amount": "160000"})
call("DELETE", f"/expenses/{exp2['id']}", tok["asst2"])

# ---------- 5. Model ----------
stages = [{"stage": s, "enabled": s != "piston", "price_uzs": p}
          for s, p in zip(STAGES, [800, 700, 2000, 300, 200, 0, 400, 300], strict=True)]
stages[2]["extra_uzs"] = 300
m = call("POST", "/models", tok["head"], 201, json={"name": f"Futbolka {RUN}", "dtf_price_uzs": 1500,
                                                    "parts": [{"name": "old", "sort": 1}], "stages": stages})
call("GET", "/models", tok["seller"])
call("GET", f"/models/{m['id']}", tok["store"])
call("PATCH", f"/models/{m['id']}", tok["head"], json={"color": "oq"})
img = io.BytesIO()
Image.new("RGB", (900, 600), (20, 120, 200)).save(img, "JPEG")
call("POST", f"/models/{m['id']}/photo", tok["head"], files={"file": ("f.jpg", img.getvalue(), "image/jpeg")})
tmp_model = call("POST", "/models", boss, 201, json={"name": f"Vaqtinchalik {RUN}"}, label="o'chirish uchun")
call("DELETE", f"/models/{tmp_model['id']}", boss)

# ---------- 6. Partiya va bosqichlar ----------
b = call("POST", "/batches", tok["head"], 201, json={"filial_id": 1,
                                                     "materials": [{"raw_material_id": raw["id"], "kg": "30"}]})
extra_b = call("POST", "/batches", tok["head"], 201, json={"filial_id": 1, "materials": [
    {"raw_material_id": raw["id"], "kg": "1"}]}, label="o'chirish uchun")
call("DELETE", f"/batches/{extra_b['id']}", tok["head"])
call("GET", "/batches", tok["head"])
call("PATCH", f"/batches/{b['id']}", tok["head"], json={"note": "Qora futbolka"})


def sw(stage, qty, extra=None, expect=201):
    body = {"stage": stage, "date": TODAY, "entries": [{"worker_id": w[stage], "qty": qty}]}
    if stage == "bichuv":
        body["model_id"] = m["id"]
    if extra:
        body.update(extra)
    return call("POST", f"/batches/{b['id']}/stage-works", tok["head"], expect, json=body, label=stage)


sw("bichuv", 100)
sw("overlok", 100)
tik = sw("tikuv", 98)
d = call("POST", f"/batches/{b['id']}/defects", tok["head"], 201, json={"stage": "tikuv", "qty": 2, "note": "Chok",
                                                                         "date": TODAY})
d2 = call("POST", f"/batches/{b['id']}/defects", tok["head"], 201, json={"stage": "raspa", "qty": 1,
                                                                          "note": "xato", "date": TODAY},
          label="o'chirish uchun")
call("DELETE", f"/defects/{d2['id']}", tok["head"])
for s in ("raspa", "chistka", "dazmol"):
    sw(s, 98)
sw("piston", 1, expect=409)
up = sw("upakovka", 90)
call("PATCH", f"/stage-works/{up['works'][0]['id']}", tok["head"], json={"qty": 98})
x = sw("upakovka", 1, expect=409)
call("GET", "/stage-works", tok["head"], params={"batch_id": b["id"]})
tmp = call("POST", f"/batches/{b['id']}/stage-works", tok["head"], 201,
           json={"stage": "bichuv", "date": TODAY, "entries": [{"worker_id": w["bichuv"], "qty": 5}]},
           label="o'chirish uchun")
call("DELETE", f"/stage-works/{tmp['works'][0]['id']}", tok["head"])
det = call("GET", f"/batches/{b['id']}", tok["head"])

# ---------- 7. Ombor, tannarx (boshliq) ----------
call("GET", "/stock", tok["store"])
call("GET", "/stock/moves", boss)
cost_b = call("GET", f"/batches/{b['id']}", boss, label="boshliq: tannarx")["cost"]
cost_h = call("GET", f"/batches/{b['id']}", tok["head"], label="bosh manager: tannarx yo'q")["cost"]
ov = call("PUT", f"/batches/{b['id']}/overhead", boss, json={"overhead_uzs": 5000})["cost"]
call("PUT", f"/batches/{b['id']}/overhead", tok["head"], 403, json={"overhead_uzs": 1}, label="bosh manager → 403")
call("PUT", f"/seller/prices/{m['id']}", tok["seller"], json={"price": "85000", "currency": "UZS"})
call("GET", "/seller/stock", tok["seller"], params={"filial_id": 1})

# ---------- 8. Mijoz va sotuv ----------
cl = call("POST", "/clients", tok["seller"], 201, json={"full_name": f"Do'kon {RUN}", "phone": "+998901112233"})
call("GET", "/clients", tok["seller"])
call("GET", f"/clients/{cl['id']}", tok["seller"])
call("PATCH", f"/clients/{cl['id']}", tok["seller"], json={"note": "doimiy"})
sale = call("POST", "/sales", tok["seller"], 201, json={"client_id": cl["id"], "date": TODAY, "items": [
    {"model_id": m["id"], "qty": 20}, {"model_id": m["id"], "qty": 2, "price": "7.5", "currency": "USD"}]})
s2 = call("POST", "/sales", tok["seller"], 201, json={"client_id": cl["id"], "date": TODAY,
                                                      "items": [{"model_id": m["id"], "qty": 3, "filial_id": 1}]},
          label="bekor qilish uchun")
call("POST", f"/sales/{s2['id']}/cancel", tok["seller"])
call("GET", "/sales", tok["seller"], params={"status": "active"})
seller_view = call("GET", f"/sales/{sale['id']}", tok["seller"], label="sotuvchi: foyda yo'q")
boss_view = call("GET", f"/sales/{sale['id']}", boss, label="boshliq: foyda bor")

# ---------- 9. Oylik va avans ----------
adv = call("POST", "/advances", tok["head"], 201, json={"worker_id": w["tikuv"], "amount_uzs": 100000, "date": TODAY})
adv2 = call("POST", "/advances", tok["head"], 201, json={"worker_id": w["bichuv"], "amount_uzs": 5000,
                                                         "date": TODAY}, label="o'chirish uchun")
call("PATCH", f"/advances/{adv['id']}", tok["head"], json={"amount_uzs": 120000})
call("DELETE", f"/advances/{adv2['id']}", tok["head"])
call("GET", "/advances", tok["head"])
pay = call("POST", "/salary-payments", tok["head"], 201, json={"worker_id": w["tikuv"], "period": MONTH,
                                                               "amount_uzs": 50000, "date": TODAY})
pay2 = call("POST", "/salary-payments", tok["head"], 201, json={"worker_id": w["dazmol"], "period": MONTH,
                                                                "amount_uzs": 1000, "date": TODAY},
            label="o'chirish uchun")
call("DELETE", f"/salary-payments/{pay2['id']}", tok["head"])
call("GET", "/salary-payments", tok["head"])
pr = call("GET", "/payroll", tok["head"], params={"month": MONTH, "filial_id": 1})
wp = call("GET", f"/payroll/{w['tikuv']}", tok["head"], params={"month": MONTH})

# ---------- 10. Statistika va lenta ----------
for s in ("overview", "production", "workers", "stock", "sales", "finance", "profit", "batch-costs"):
    call("GET", f"/stats/{s}", boss, params={"from": TODAY, "to": TODAY} if s not in ("stock", "batch-costs") else None)
call("GET", "/activity", boss)
call("GET", "/activity", tok["head"], label="bosh manager")

# ---------- 11. Ruxsatlar (namuna) ----------
call("GET", "/stats/overview", tok["seller"], 403, label="sotuvchi → 403")
call("POST", "/raw-materials", tok["head"], 403, json={"filial_id": 1, "name": "X", "weight_kg": "1",
                                                       "price_per_kg": "1", "date": TODAY}, label="bosh manager → 403")
call("GET", "/raw-materials", tok["asst2"], 403, params={"filial_id": 1}, label="boshqa filial → 403")
call("GET", "/me", None, 401, label="tokensiz → 401")

# ---------- 12. O'z parolini o'zgartirish ----------
np = call("POST", "/me/password", tok["seller"], json={"old_password": "Parol1234", "new_password": "4444"})
call("GET", "/me", tok["seller"], 401, label="eski token → 401")
call("GET", "/me", np["access"], label="yangi token")
login(phones["seller"], "4444")

# ---------- 13. Chiqish ----------
call("POST", "/auth/logout", json={"refresh": r2["refresh"]})
call("POST", "/auth/refresh", expect=401, json={"refresh": r2["refresh"]}, label="logoutdan keyin")

# ---------- Natija ----------
spec = c.get(API + "/openapi.json").json()["paths"]
all_ops = {(meth.upper(), re.sub(r"\{[^}]+\}", "{id}", p.removeprefix("/api/v1")))
           for p, ops in spec.items() for meth in ops}
missing = sorted(all_ops - covered)
bad = [r for r in results if r[2] != r[3]]
for meth, path, exp_, got, note in results:
    mark = "OK " if exp_ == got else "XATO"
    print(f"{mark} {got} {meth:6} {path}" + (f"  — kutilgan {exp_}: {note}" if exp_ != got else ""))
print()
print(f"So'rovlar: {len(results)}, xato: {len(bad)}")
print(f"OpenAPI'dagi amallar: {len(all_ops)}, qamrab olindi: {len(all_ops) - len(missing)}")
if missing:
    print("Qamrab olinmagan:", missing)
assert cost_h is None and seller_view["profit_uzs"] is None and boss_view["profit_uzs"] is not None
print("Tannarx 1 dona: ishlab chiqarish", cost_b["production_unit_uzs"], "+ xarajat", ov["overhead_unit_uzs"], "=",
      ov["unit_cost_uzs"], "| sotuv foydasi (boshliq):", boss_view["profit_uzs"],
      "| sotuvchi ko'radimi:", seller_view["profit_uzs"] is not None)
print("Partiya:", det["code"], det["status"], "| tikuv rate:", tik["works"][0]["rate_uzs"],
      "| sotuv:", sale["total_uzs"], "so'm | 1-filial oylik jami:", pr["totals"]["earned_uzs"],
      "| tikuvchi qoldig'i:", wp["summary"]["closing_uzs"])
sys.exit(1 if bad or missing else 0)
