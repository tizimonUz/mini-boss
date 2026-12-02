# mini BOSS — tikuv sexi backendi

Tikuv sexini boshqarish tizimining server qismi: ish yozish, oylik, mato ombori, sotuv, buyurtmalar, hisobotlar.
Flutter ilovasi (telefon) va kompyuter dasturi shu backendga ulanadi, internet bo'lmasa ham ishlaydi (offline sinxronizatsiya).

**Texnologiyalar:** Python 3.14 · FastAPI (async) · SQLAlchemy 2 · MySQL 8 · Alembic · JWT · WebSocket

---

## 1. O'rnatish (birinchi marta)

Kerak: **Python 3.14**, **MySQL 8** (ishlab turgan bo'lishi kerak).

```powershell
# 1) Virtual muhit va kutubxonalar
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt

# 2) Sozlamalar: namunadan nusxa olib, qiymatlarni to'ldiring
copy .env.example .env
#    .env ichida: DB_USER/DB_PASSWORD ga vaqtincha root ma'lumotlarini yozing,
#    SECRET_KEY uchun tasodifiy kalit yarating:
.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(64))"

# 3) Bazani yaratish (MySQL'da, bir marta)
#    CREATE DATABASE mini_boss CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

# 4) Jadvallarni yaratish (21 ta jadval)
.venv\Scripts\alembic upgrade head

# 5) Ilova uchun cheklangan MySQL foydalanuvchisi (root o'rniga). .env ni o'zi yangilaydi
.venv\Scripts\python -m app.db_foydalanuvchi_yarat

# 6) Boshlang'ich hisoblar (bos, admin, 2 boshqaruvchi, sotuvchi). Login/parollar hisoblar.txt ga yoziladi
.venv\Scripts\python -m app.hisoblar_yarat
```

> ⚠️ `hisoblar.txt` da parollar ochiq turadi: egalariga bergach, faylni o'chiring.
> `.env` va `hisoblar.txt` gitga tushmaydi (`.gitignore`).

---

## 2. Ishga tushirish

```powershell
.\ishga_tushir.ps1          # oddiy rejim
.\ishga_tushir.ps1 -Dev     # dasturlash: kod o'zgarsa server o'zi qayta yuklanadi
```
Skript migratsiyalarni qo'llaydi va manzillarni ko'rsatadi:
- shu kompyuterdan: `http://127.0.0.1:8000`
- telefondan (bir xil Wi-Fi'da): `http://<noutbuk IP>:8000`
- tekshirish: `/health` → `{"status": "ok"}`
- API hujjati (faqat `DEBUG=true` bo'lsa): `/docs`

**Telefondan ulanish uchun** bir marta, administrator PowerShell'ida (faqat uy/ish tarmog'i uchun ochiladi):
```powershell
New-NetFirewallRule -DisplayName "mini BOSS API" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Private
```

---

## 3. Testlar

```powershell
.venv\Scripts\python -m pytest          # hammasi (13 test, ~500 tekshiruv)
.venv\Scripts\python -m pytest -s -v    # har bir tekshiruv ekranga chiqadi
.venv\Scripts\python -m pytest tests/test_sotuv.py   # bitta modul
```
Testlar **alohida `mini_boss_test` bazasida** ishlaydi (o'zi yaratiladi) va haqiqiy `mini_boss` bazasiga hech qachon tegmaydi.
Rasmlar vaqtinchalik papkaga yoziladi. **Har qanday o'zgarishdan keyin testlarni ishga tushiring.**

---

## 4. Rollar

| Rol | Kim | Nima qila oladi |
|---|---|---|
| **bos** (1) | sex egasi | hammasi: xodimlar, narxlar, oylik, to'lovlar, hisobotlar, Excel, audit jurnali |
| **admin** (1) | asosiy ish boshqaruvchi | boshqaruvchilar ishini **kuzatadi va tuzatadi**: hamma bo'limlar, ish narxi/summasi, kim qancha yozgani (`/ish-yozuvlari/yozuvchilar`), istalgan sanani tuzatish; mato ombori, sotuvga berish. **Oylik, sotuv narxi, xodim qo'shish yo'q** |
| **boshqaruvchi** (2) | oddiy ish boshqaruvchi | o'ziga biriktirilgan bo'limlarga ish yozish (bugungi), mato kirim/chiqim, sotuvga berish. **Narx va pulni ko'rmaydi** |
| **sotuvchi** (1) | sotuv | tayyor mahsulotni sotish, mijozlar, buyurtmalarni ko'rish, o'z oyligi. **Narxni ko'rmaydi** |
| **tikuvchi** | ishchi | **ilovaga kirmaydi** (login/parol yo'q, telefon ixtiyoriy). Unga ish yoziladi, oylik hisoblanadi |

Ochiq ro'yxatdan o'tish yo'q: hisoblarni faqat bos yaratadi (`python -m app.hisoblar_yarat` → `hisoblar.txt`,
har bir hisob ruxsatlari bilan). Batafsil ruxsatlar: `ruxsatlar_fastapi.md` (undagi eski nomlar: boshliq → **bos**,
boshqaruvchi → **boshqaruvchi**, ishchi → **tikuvchi**; asosiy boshqaruvchi (**admin**) keyin qo'shilgan).

---

## 5. API (116 endpoint + WebSocket)

Barcha so'rovlarda (kirishdan tashqari) sarlavha: `Authorization: Bearer <access_token>`.

| Bo'lim | Asosiy yo'llar |
|---|---|
| **Kirish** | `POST /auth/kirish` (telefon + parol) · `/auth/yangilash` · `/auth/chiqish` · `GET`/`PUT /auth/men` (o'z profili) · `PUT /auth/men/parol` · `PUT`/`DELETE /auth/men/rasm` |
| **Xodimlar** | `/foydalanuvchilar` (+ `/parol`, `/bloklash`, `/faollashtirish`, `/chiqarish`, `/bolimlar`, `/rasm`) |
| **Bo'limlar** | `/bolimlar` · `/bolimlar/{id}/ishchilar` · `/bolimlar/{id}/bugun` |
| **Ma'lumotnomalar** | `/modellar` · `/mahsulot-turlari` · `/ranglar` · `/razmerlar` · `GET /malumotnomalar` (hammasi bittada) |
| **Ish yozish** | `/ish-yozuvlari` · `/ish-yozuvlari/bugun-yozganlarim` · `/men/ish-yozuvlari` · `/ishbay-narxlar` |
| **Oylik** | `/oylik/davrlar` (+ `/yopish`, `/ochish`, `/xodimlar`, `/excel`) · `/oylik/hisoblar/{id}` · `/oylik/tolovlar` · `/men/oylik` |
| **Mato ombori** | `/matolar` · `/yetkazib-beruvchilar` · `/ombor/mato-kirim` · `/ombor/bichuvga` · `/ombor/brak` · `/ombor/tuzatish` · `/ombor/mato-qoldigi` · `/ombor/mato-harakatlari` |
| **Sotuv** | `/sotuvlar` · `/mijozlar` · `/ombor/tayyor-mahsulot` |
| **Buyurtmalar** | `/buyurtmalar` (bajarilish foizi va tarkibi bilan) |
| **Bosh sahifalar** | `/panel/bos` · `/panel/admin` · `/panel/sotuvchi` |
| **Hisobotlar** | `/hisobotlar/ishlab-chiqarish` · `/hisobotlar/sotuv` · `/hisobotlar/mato` (har birida `/excel`) |
| **Rasmlar** | `PUT /modellar/{id}/rasm` · `PUT /matolar/{id}/rasm` · `GET /rasmlar/...` |
| **Sinxronizatsiya** | `GET /sync/pull` · `POST /sync/push` · `WS /ws` |
| **Audit** | `GET /audit-jurnali` (faqat bos) |
| **Tizim** | `GET /health` |

To'liq ro'yxat, so'rov/javob namunalari bilan: server `DEBUG=true` da ishlayotganda `/docs`.

📱 **Flutter ilovasi uchun qo'llanma:** [`docs/flutter_qollanma.md`](docs/flutter_qollanma.md) — login va tokenlar,
xatolar, har bir ekran qaysi endpointni chaqiradi, offline navbat, real-time, rasmlar, Excel (Dart kod namunalari bilan).

**Xabarlar** (xatolar) kirill yozuvida qaytadi: Flutter ularni foydalanuvchiga to'g'ridan-to'g'ri ko'rsatadi.
**Vaqtlar** bazada va API'da **UTC**'da; ilova Toshkent vaqtiga (+05:00) o'giradi. "Bugun" esa server tomonda Toshkent bo'yicha hisoblanadi.

---

## 6. Offline ishlash

```
Internet BOR:   WS /ws ga ulanib turadi → {"tur":"ozgarish"} signali kelsa → GET /sync/pull
Internet YO'Q:  amallar telefondagi navbatga yoziladi (har birida uuid)
Internet KELDI: POST /sync/push (navbatdagilar)  →  GET /sync/pull
```
- `/sync/pull?kursor=...` — oxirgi marta olgandan beri o'zgarganlar (har bir rolga faqat o'zinikini). Javobdagi
  `keyingi_kursor`ni saqlab qo'ying; `yana_bor: true` bo'lsa darhol yana so'rang. Yozuvlarni id bo'yicha upsert qiling.
- `/sync/push` — navbatdagi amallar (eng ko'pi 200 ta). Har biriga alohida javob: `ok` · `rad_etildi` (qoida buzilgan,
  foydalanuvchiga ko'rsating) · `xato` (keyinroq qayta yuboring). **Takror yuborilsa ikki marta yozilmaydi** (uuid).
- Offline'da: yangi mijoz, sotuv, ish yozuvi, mato kirim/bichuvga/brak va ularni tuzatish. Qolganlari internet talab qiladi.
- Offline'da yaratilgan mijozga offline sotuv: sotuvda `mijoz_uuid` yuboriladi.
- Admin/sotuvchi offline yozgan amal **3 kungacha** orqaga sana bilan qabul qilinadi (oddiy so'rovda faqat bugun).

---

## 7. Xavfsizlik (qisqacha)

- Parollar **argon2** bilan; 5 ta xato urinishdan keyin hisob 15 daqiqaga bloklanadi; login'ga bitta IP'dan daqiqasiga 10 ta urinish.
- Access token 30 daqiqa, refresh token 30 kun (har yangilanishda almashadi). Chiqish, parol o'zgarishi, bloklash —
  tokenlar **darhol** ishlamay qoladi. Rol har so'rovda **bazadan** tekshiriladi.
- Server klientga ishonmaydi: narx, summa, `yozgan_id`/`bergan_id`, sana — server qo'yadi. Ombor qoldig'idan ko'p
  sotib/berib bo'lmaydi (bir vaqtdagi so'rovlarda ham — `SELECT ... FOR UPDATE`).
- Ilova MySQL'ga **cheklangan foydalanuvchi** (`mini_boss_api`) bilan ulanadi: DROP/ALTER/CREATE huquqi yo'q.
- **Audit jurnali**: kim, qachon, nimani o'zgartirgani (eski → yangi). Baza darajasida qulflangan — uni hech kim
  (root ham) o'zgartira yoki o'chira olmaydi. Parollar jurnalga tushmaydi.
- Rasmlar qayta chiziladi (EXIF/GPS va yashirin kod o'chadi), faqat kirgan foydalanuvchiga beriladi.
- Excel'da formula-hujumdan himoya; xatoliklarda ichki ma'lumot chiqmaydi; xavfsizlik sarlavhalari.

---

## 8. Loyiha tuzilishi

```
app/
  main.py               ilova, routerlar, fon vazifasi
  database/             ulanish (async), sozlamalar (.env)
  models/               21 ta jadval (SQLAlchemy)
  schemas/              so'rov/javob sxemalari (Pydantic)
  routers/              endpointlar (har modul alohida fayl)
  services/             biznes-mantiq: ombor, oylik, buyurtma, sinxron, audit, rasm, hisobot, real-time
  utils/                xavfsizlik, ruxsatlar (deps), himoya, Excel
  hisoblar_yarat.py     boshlang'ich hisoblar
  db_foydalanuvchi_yarat.py   cheklangan MySQL foydalanuvchi
alembic/versions/       baza migratsiyalari
tests/                  avtomatik testlar (pytest)
media/                  yuklangan rasmlar (gitga tushmaydi)
```

---

## 9. Baza sxemasini o'zgartirish

Model (`app/models/`) o'zgargandan keyin:
```powershell
.venv\Scripts\alembic revision --autogenerate -m "nima o'zgardi"
# alembic/versions/ dagi yangi faylni ko'zdan kechiring, keyin:
.venv\Scripts\alembic upgrade head
.venv\Scripts\alembic check      # "No new upgrade operations detected" bo'lishi kerak
.venv\Scripts\python -m pytest
```
Migratsiyalar `.env` dagi `MIGRATSIYA_DB_USER` bilan bajariladi (ilova foydalanuvchisida jadval o'zgartirish huquqi yo'q).

---

## 10. Zaxira (backup)

Baza (mysqldump, triggerlar bilan) va `media/` rasmlari bitta faylga: `zaxira/mini_boss_YYYY-MM-DD_HHMMSS.zip`.

```powershell
# Bir marta: faqat o'qiy oladigan zaxira foydalanuvchisi (.env ga yoziladi)
.venv\Scripts\python -m app.zaxira_foydalanuvchi_yarat
# Har kuni 21:00 da avtomatik (noutbuk o'chiq bo'lsa, yoqilganda). Natija: zaxira\zaxira.log
.\zaxira_rejalashtir.ps1

.venv\Scripts\python -m app.zaxira              # hozir zaxira olish
.venv\Scripts\python -m app.zaxira royxat       # mavjud zaxiralar
.venv\Scripts\python -m app.zaxira tekshir      # oxirgi zaxirani vaqtinchalik bazaga tiklab tekshirish (oyiga 1 marta)
.venv\Scripts\python -m app.zaxira tikla zaxira\mini_boss_....zip --tasdiqlayman
                                                 # ASOSIY bazani tiklash: avval serverni to'xtating;
                                                 # joriy holat avtomatik zaxiralanadi
```

- 14 kundan eskilari o'chiriladi, lekin eng yangi 3 tasi doim qoladi (`ZAXIRA_SAQLASH_KUN`, `ZAXIRA_KAMIDA`).
- **Ikkinchi joy:** `.env` da `ZAXIRA_NUSXA_DIR=D:\GoogleDrive\miniboss` (fleshka yoki bulut papkasi) — noutbuk
  diski buzilsa ham zaxira qoladi. Ikkinchi joy ulanmagan bo'lsa, asosiy zaxira baribir olinadi.
- `ishga_tushir.ps1` yangi migratsiyadan oldin avtomatik zaxira oladi.
- Zaxirada parol hashlari va xodimlarning shaxsiy ma'lumotlari bor: faylni begonaga bermang, gitga qo'shilmaydi.

## 11. Serverga chiqarishdan oldin (keyinroq)

Hozir backend noutbukda ishlaydi. Internetdagi serverga chiqarishda:
- [ ] domen va **HTTPS** (Nginx/Caddy reverse proxy), uvicorn `--proxy-headers` bilan
- [ ] `.env`: `DEBUG=false`, yangi `SECRET_KEY`, kuchli parollar
- [ ] MySQL faqat server ichida (3306 port tashqariga yopiq)
- [ ] zaxira: `app.zaxira` ni cron/systemd timer bilan har kuni; nusxani boshqa joyga (server buzilsa ham qolsin)
- [ ] bir nechta worker bo'lsa: login limiti va real-time signal uchun Redis
