import uuid

from conftest import BOSS_PASSWORD, Api, err, login, ok


def test_health_and_login(client, boss):
    assert ok(client.get("/api/v1/health"))["status"] == "ok"
    me = ok(boss.get("/me"))
    assert me["role"] == "boss" and me["filial_id"] is None
    assert len(ok(boss.get("/filials"))) == 3


def test_wrong_password_and_block(client, boss):
    for _ in range(4):
        err(client.post("/api/v1/auth/login", json={"phone": "90 000 00 00", "password": "xato-parol"}), 401, "UNAUTHORIZED")
    e = err(client.post("/api/v1/auth/login", json={"phone": "90 000 00 00", "password": "xato-parol"}), 429, "LOGIN_BLOCKED")
    assert "15 daqiqa" in e["message"]
    # to'g'ri parol bilan ham bloklangan
    err(client.post("/api/v1/auth/login", json={"phone": "90 000 00 00", "password": BOSS_PASSWORD}), 429, "LOGIN_BLOCKED")


def test_unknown_login(client):
    err(client.post("/api/v1/auth/login", json={"phone": "99 999 99 99", "password": "x"}), 401)


def test_no_token_and_bad_token(client):
    err(client.get("/api/v1/me"), 401, "UNAUTHORIZED")
    err(Api(client, "bad.token.value").get("/me"), 401, "UNAUTHORIZED")


def test_refresh_rotation_and_reuse(client):
    t1 = ok(client.post("/api/v1/auth/login", json={"phone": "90 000 00 00", "password": BOSS_PASSWORD}))
    t2 = ok(client.post("/api/v1/auth/refresh", json={"refresh": t1["refresh"]}))
    assert t2["refresh"] != t1["refresh"]
    # eski refresh qayta ishlatilsa — hamma sessiyalar bekor bo'ladi
    err(client.post("/api/v1/auth/refresh", json={"refresh": t1["refresh"]}), 401)
    err(client.post("/api/v1/auth/refresh", json={"refresh": t2["refresh"]}), 401)


def test_logout(client):
    t = ok(client.post("/api/v1/auth/login", json={"phone": "90 000 00 00", "password": BOSS_PASSWORD}))
    ok(client.post("/api/v1/auth/logout", json={"refresh": t["refresh"]}))
    err(client.post("/api/v1/auth/refresh", json={"refresh": t["refresh"]}), 401)


def test_block_user_revokes_immediately(client, boss, staff):
    seller = staff["seller"]
    ok(seller.get("/me"))
    ok(boss.patch(f"/users/{seller.id}", {"is_active": False}))
    err(seller.get("/me"), 401)
    err(client.post("/api/v1/auth/login", json={"phone": "900000005", "password": "Parol1234"}), 401)


def test_reset_password(client, boss, staff):
    head = staff["head"]
    ok(boss.post(f"/users/{head.id}/reset-password", {"password": "4321"}))
    err(head.get("/me"), 401)
    err(client.post("/api/v1/auth/login", json={"phone": "+998 90 000 00 01", "password": "Parol1234"}), 401)
    login(client, "head", "4321")


def test_user_rules(boss, staff):
    e = err(boss.post("/users", {"full_name": "X", "phone": "911111111", "password": "Parol1234", "role": "head_manager",
                                 "filial_id": 2}), 422, "VALIDATION_ERROR")
    assert "asosiy" in e["message"]
    err(boss.post("/users", {"full_name": "X", "phone": "911111112", "password": "Parol1234", "role": "seller",
                             "filial_id": 1}), 422)
    err(boss.post("/users", {"full_name": "X", "phone": "911111113", "password": "123", "role": "seller"}), 422)
    err(boss.post("/users", {"full_name": "X", "phone": "90-000-00-01", "password": "Parol1234", "role": "seller"}), 409, "PHONE_TAKEN")
    err(boss.patch(f"/users/{boss.id}", {"is_active": False}), 409, "SELF_LOCK")
    for who in ("head", "asst2", "store", "seller"):
        err(staff[who].get("/users"), 403, "FORBIDDEN")
        err(staff[who].post("/users", {"full_name": "X", "phone": "911111114", "password": "Parol1234", "role": "seller"}),
            403)


def test_idempotency(boss):
    key = str(uuid.uuid4())
    body = {"full_name": "Mijoz", "phone": "+998901234567"}
    r1 = boss.post("/clients", body, key=key)
    r2 = boss.post("/clients", body, key=key)
    assert r1.status_code == r2.status_code == 201
    assert r1.json() == r2.json()
    assert r2.headers.get("idempotent-replayed") == "true"
    assert ok(boss.get("/clients"))["total"] == 1
    # boshqa kalit — yangi yozuv
    ok(boss.post("/clients", body), 201)
    assert ok(boss.get("/clients"))["total"] == 2


def test_idempotency_required(boss):
    r = boss.c.post("/api/v1/clients", json={"full_name": "A"}, headers={"Authorization": f"Bearer {boss.token}"})
    err(r, 422, "VALIDATION_ERROR")
    r = boss.c.post("/api/v1/clients", json={"full_name": "A"},
                    headers={"Authorization": f"Bearer {boss.token}", "Idempotency-Key": "123"})
    err(r, 422, "VALIDATION_ERROR")


def test_idempotency_not_stored_for_401(client, boss):
    key = str(uuid.uuid4())
    bad = Api(client, "bad.token.x")
    err(bad.post("/clients", {"full_name": "A"}, key=key), 401)
    ok(boss.post("/clients", {"full_name": "A"}, key=key), 201)


def test_validation_message_uzbek(boss):
    e = err(boss.post("/clients", {"phone": "+998"}), 422, "VALIDATION_ERROR")
    assert e["details"]["fields"]
    assert any(f["field"] == "full_name" and f["message"] == "Majburiy maydon" for f in e["details"]["fields"])


def test_phone_formats_and_own_password(client, boss, staff):
    for variant in ("90 000 00 01", "+998900000001", "998 90 000-00-01", "(90) 000 00 01"):
        assert ok(client.post("/api/v1/auth/login", json={"phone": variant, "password": "Parol1234"}))["user"]["role"]             == "head_manager"
    err(client.post("/api/v1/auth/login", json={"phone": "12345", "password": "Parol1234"}), 401)
    head = staff["head"]
    assert ok(head.get("/me"))["phone"] == "+998 90 000 00 01"
    err(head.post("/me/password", {"old_password": "xato", "new_password": "1111"}), 422, "VALIDATION_ERROR")
    err(head.post("/me/password", {"old_password": "Parol1234", "new_password": "123"}), 422)
    t = ok(head.post("/me/password", {"old_password": "Parol1234", "new_password": "1111"}))
    err(head.get("/me"), 401)  # eski token bekor
    head.token = t["access"]
    ok(head.get("/me"))  # yangi token ishlaydi
    login(client, "head", "1111")
    # boshliq o'z parolini ham, boshqanikini ham o'zgartiradi
    boss.token = ok(boss.post("/me/password", {"old_password": BOSS_PASSWORD, "new_password": "9999"}))["access"]
    login(client, "boss", "9999")
    ok(boss.post(f"/users/{staff['seller'].id}/reset-password", {"password": "5555"}))
    login(client, "seller", "5555")
    # telefonni almashtirish
    u = ok(boss.patch(f"/users/{head.id}", {"phone": "93 123 45 67"}))
    assert u["phone"] == "+998 93 123 45 67"
    login(client, "931234567", "1111")
    err(boss.patch(f"/users/{head.id}", {"phone": "90 000 00 05"}), 409, "PHONE_TAKEN")
    assert ok(boss.get("/users", q="93 123"))["total"] == 1
