# Tikuv sexi — Backend

3 filialli tikuv sexi uchun REST API. **Python 3.12 + FastAPI + MySQL 8** (SQLAlchemy 2, Alembic).
TZ: `Tikuv sexi - Backend TZ.docx`.

## Lokal ishga tushirish (Windows)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
copy .env.example .env        # qiymatlarni to'ldiring
.venv\Scripts\alembic upgrade head
.venv\Scripts\python -m app.seed               # 3 filial + boshliq (SEED_BOSS_PHONE / SEED_BOSS_PASSWORD)
.venv\Scripts\uvicorn app.main:app --reload    # http://127.0.0.1:8000/docs
.venv\Scripts\python -m app.cron               # (ixtiyoriy) kurs, zaxira, tozalash
```

Swagger: `/docs`, ReDoc: `/redoc`, OpenAPI: `/api/v1/openapi.json`.

## Testlar

```powershell
.venv\Scripts\python -m pytest                 # 60 ta test, faqat TEST_DB_NAME bazasida
.venv\Scripts\python scripts\perf_check.py     # bir yillik ma'lumotda statistika tezligi (< 2 s)
.venv\Scripts\ruff check app tests
```

Testlar asosiy bazaga tegmaydi: `TEST_DB_NAME` `_test` bilan tugashi shart, aks holda ishga tushmaydi.
Markaziy bank testlarda soxta (FakeCbu) bilan almashtiriladi.

TZ tekshiruv ro'yxati bo'yicha qamrov:

| Talab | Test |
|---|---|
| Har rol: matritsadagi "—" → 403; bosh manager 2-, 3-filialda faqat o'qiydi | `test_permissions.py` |
| Bir lotdan bir vaqtda 2+ so'rov qoldiqni manfiy qilmaydi (haqiqiy server, parallel) | `test_production.py::test_parallel_*` |
| Bosqich soni oldingidan oshmaydi; o'chirilgan bosqichga yozuv yo'q | `test_production.py` |
| Model narxi o'zgarsa eski ish haqi o'zgarmaydi (snapshot) | `test_rate_snapshot_and_formula` |
| Kurs har kuni; dam olish kuni — oldingi; o'tgan sana — arxivdan; CBU ishlamasa — fallback | `test_warehouse.py`, `test_misc.py` |
| Bir xil Idempotency-Key → 1 ta yozuv | `test_auth.py::test_idempotency` |
| Oylik hisobi qo'lda hisoblangan bilan bir xil | `test_payroll_manual_calc` |
| Statistika = batafsil ro'yxatlar yig'indisi | `test_stats_match_lists` |
| Zaxiradan tiklash | `python -m app.backup --restore FILE --db BAZA` (sinab ko'rilgan) |

## Tuzilma

```
app/
  main.py          ilova, middleware, routerlar
  config.py        sozlamalar (.env), Toshkent vaqti
  models.py        26 ta jadval
  perms.py         rollar matritsasi;   deps.py — token → foydalanuvchi → rol → filial
  idempotency.py   Idempotency-Key middleware
  currency.py      Markaziy bank kursi, so'mga o'girish (0,5 yuqoriga)
  audit.py         faoliyat lentasi
  services/        production.py (bosqich zanjiri), stock.py (qulflangan qoldiq + jurnal)
  routers/         auth, users, common, warehouse, workers, models_, batches, sales, payroll, stats
  cron.py          00:10 kurs (xato bo'lsa har soat), 03:00 zaxira, har soat tozalash
  backup.py        mysqldump → .sql.gz, 14 kun; --restore
alembic/           migratsiyalar
tests/             pytest
Dockerfile, docker-compose.yml, Caddyfile    deploy (api + mysql + cron + HTTPS)
```

## Deploy (server)

```bash
cp .env.example .env    # DB_HOST=db, kuchli parollar, DOMAIN, CORS_ORIGINS
docker compose --env-file .env up -d --build
# staging alohida:
docker compose -p tikuv_staging --env-file .env.staging up -d --build
```

`api` konteyneri ishga tushganda `alembic upgrade head` va seed o'zi bajariladi. HTTPS — Caddy (Let's Encrypt).
MySQL porti tashqariga ochilmaydi. Zaxiralar `app_data` volume'ida (`/data/backups`) — ularni vaqti-vaqti bilan
serverdan tashqariga ham ko'chirib turish tavsiya etiladi.

> Docker fayllari yozilgan, lekin bu noutbukda Docker yo'qligi sababli lokal sinalmagan — serverga
> chiqarishdan oldin staging'da tekshiriladi.

## TZ'dan farqlar va qabul qilingan qarorlar

1. **Baza — MySQL 8** (TZ'da PostgreSQL tavsiya edi). `jsonb` o'rniga `JSON`; qulflash `SELECT … FOR UPDATE`,
   izolyatsiya `READ COMMITTED`.
2. **Ochiq savollar** TZ'dagi qavs ichidagi variant bo'yicha: narx 1 kg uchun; DTF bichuvchining stavkasiga;
   razmer yo'q; sotuvchi 3 filialdan oladi; avansni filial manageri va boshliq beradi.
3. **Qo'shimcha xizmat har bir bo'limning o'z ichida** (`stages[].extra_uzs`), narxi bilan yonma-yon kiritiladi:
   bitta bo'limda ham, bir nechtasida ham bo'lishi mumkin, kiritilmagan bo'limda 0.
   stavka(s) = narx(s) + qo'shimcha xizmat(s) (+ DTF, faqat bichuvda). *(Foydalanuvchi qarori, 2026-12-14.)*
4. **Partiya holati**: `done` faqat bichuv yozuvi bo'lgandan keyin (aks holda yangi partiya darhol "tugagan"
   bo'lib qolardi).
5. **Bichuvda brak yozilmaydi** — bichuvda yaroqli bichilgan son kiritiladi. *(Foydalanuvchi tasdiqladi.)*
6. **Model almashtirish**: bichuvdan keyingi bosqichlarda yozuv/brak bo'lmasa — `PATCH /batches/{id}`; bunda bichuv
   yozuvlari stavkasi yangi model bo'yicha qayta hisoblanadi (bu xatoni tuzatish, narx o'zgarishi emas).
7. **Bosqichni yoqish/o'chirish** model bo'yicha ish yozilgandan keyin taqiqlanadi (`MODEL_LOCKED`) — aks holda
   ochiq partiyalar hisobi buziladi. Narxni o'zgartirish doim mumkin.
8. **Kelajakdagi sana** bilan yozuv kiritib bo'lmaydi (422).
9. **"Yaratgan + boshliq" qoidasi** biznes yozuvlariga qo'llanadi (xomashyo, xarajat, partiya, bosqich yozuvi, brak,
   chiqim, sotuv, avans, oylik). Ma'lumotnomalar (hodim, model, mijoz) — rol ruxsati bo'yicha.
10. **Chiqim yo'q — sotuvchi to'g'ridan-to'g'ri filial omboridan sotadi** (hamma filial mahsulotini;
    `GET /seller/stock?filial_id=` bilan filtrlaydi). Sotuv qatorida `filial_id` berilsa — shu filialdan, berilmasa —
    avtomatik 1-filialdan boshlab. Mahsulot partiyalardan FIFO bo'yicha olinadi. *(Foydalanuvchi qarori, 2026-12-14;
    TZ'dagi `issues` jadvallari va endpointlari olib tashlandi.)*
19. **Tannarx va sof foyda (faqat boshliq ko'radi)**: 1 dona tannarxi = mato ulushi (partiya matosi puli ÷ bichilgan
    dona) + har bir bo'limning 1 donaga o'rtacha haqi + boshliq qo'shgan xarajat (`PUT /batches/{id}/overhead`,
    svet, suv va h.k.). Sof foyda = sotuv summasi − sotilgan partiyalar tannarxi. Boshliq: `GET /batches/{id}` →
    `cost`, `GET /sales` → `cost_uzs/profit_uzs`, `GET /stats/profit`, `GET /stats/batch-costs`; boshqalarga `null`.
    Xarajat keyin o'zgarsa, oldingi sotuvlar foydasi ham qayta hisoblanadi. *(Foydalanuvchi qarori, 2026-12-14.)*
11. **Hodim lavozimi** bosqich yozuvida tekshirilmaydi (hodim boshqa bosqichga yordam berishi mumkin). Faqat filiali
    va faolligi tekshiriladi.
12. **Idempotency-Key**: `/auth/*` dan tashqari barcha POST'larda. 401 va 5xx javoblar saqlanmaydi (token
    yangilangach xuddi shu kalit bilan qayta yuborish mumkin). Bir vaqtda kelgan ikkinchi so'rov — 409
    `REQUEST_IN_PROGRESS`.
13. **Bosh managerning faoliyat lentasi**: roli `assistant_manager` bo'lgan yozuvlar + 1-filial yozuvlari.
14. **Qo'shimcha endpointlar**: `PATCH /batches/{id}`, `GET /stage-works`, `GET /issues`, `GET /issues/{id}`,
    yakka yozuvlar uchun `GET /…/{id}`.
15. **Qo'shimcha xato kodlari**: `RATE_UNAVAILABLE` (kurs umuman yo'q va CBU ishlamayapti), `LOGIN_TAKEN`,
    `SELF_LOCK`, `ALREADY_CANCELLED`, `REQUEST_IN_PROGRESS`, `FILE_TOO_LARGE`, `INTERNAL_ERROR`.
16. Sotuvchi 1 ta (TZ). Kelajakda bir nechta sotuvchi bo'lsa, zaxira sotuvchi bo'yicha ham ajratiladi.
17. **Kirish telefon raqami + parol bilan** (`POST /auth/login {"phone", "password"}`); raqam har qanday ko'rinishda
    kiritilishi mumkin ("90 000 00 00", "+998900000000"), bir xil saqlanadi. **Parol kamida 4 belgi** (TZ'da 8 edi).
    Har kim o'z parolini o'zgartiradi (`POST /me/password`), boshliq — hammanikini (`POST /users/{id}/reset-password`).
    *(Foydalanuvchi qarori, 2026-12-14.)*
18. Bloklash, rol/filial o'zgartirish va parol tiklash — **access token ham shu zahoti** bekor bo'ladi
    (token_version). Eski refresh token qayta ishlatilsa — barcha sessiyalar bekor qilinadi.
