# Тикув цехи · mini BOSS — FastAPI ruxsatlar hujjati

Bu hujjat `mini_boss_sxema.sql` bazasi (21 jadval, o'zbekcha nomlar) uchun yoziladigan FastAPI backendida **kim, qaysi endpointda, nimani** qila olishini belgilaydi: SELECT (ko'rish), INSERT (qo'shish), UPDATE (o'zgartirish), DELETE (o'chirish).

ERD rasmi: `mini_boss_erd.png`.

---

## 1. Rollar (`foydalanuvchilar.rol`)

| Rol | Kim | Dizayndagi ekranlari |
|---|---|---|
| `boshliq` | **Бошлиқ**, sex egasi | 5. Бошлиқ: бош саҳифа · 6. Ойлик · Омбор · Бошқарувчилар · Excel · Заказ |
| `boshqaruvchi` | **Бошқарувчи** (Дилфуза, Нилуфар, Моҳира) | 2. Бошқарувчи: бош саҳифа · 3. Иш ёзиш · 4. Бўлим ичи · 7. Мато келди · 8. Сотувга бериш |
| `ishchi` | **Ишчи** (Малика Каримова, Дилноза Юсупова...) | Dizaynda alohida ekrani yo'q. "Hamma login-parol bilan kiradi" degan talab uchun qo'shildi: faqat o'z ishini va o'z oyligini ko'radi |

> Agar ishchilar ilovaga kirmasa, ularga parol bermaysiz yoki `faol = 0` qilasiz. Jadval o'zgarmaydi.

---

## 2. Kirish (login) tartibi

1. **Login = telefon raqami** (`foydalanuvchilar.telefon`, `+998XXXXXXXXX`, UNIQUE, bazada `CHECK` bilan tekshiriladi).
2. **Parol** `bcrypt` yoki `argon2` bilan hash qilinib `foydalanuvchilar.parol_hash` ga yoziladi (`passlib`). Ochiq parol hech qayerda saqlanmaydi va API javobida hech qachon `parol_hash` qaytmaydi.
3. Kirish ekranidagi "Ҳисобингизни танланг" plitkalari (Бошлиқ, Нилуфар, Дилфуза, Моҳира) qulaylik uchun qoladi: plitka bosilsa telefon raqami avtomatik to'ladi, foydalanuvchi parolni kiritadi. Plitkalar ro'yxati qurilmaning o'zida saqlanadi (shu qurilmada oxirgi kirganlar). Serverdan hamma foydalanuvchilar ro'yxati **berilmaydi**.
4. Javob: qisqa muddatli **access token** (JWT, 30 daqiqa, ichida `sub = id`, `rol`) va **refresh token** (30 kun). Refresh token hash'i `kirish_sessiyalari.token_hash` ga yoziladi.
5. 5 marta noto'g'ri parol: `xato_urinishlar` oshadi, `bloklangan_gacha = hozir + 15 daqiqa`.
6. `faol = 0` bo'lgan foydalanuvchi kira olmaydi, eski tokenlari ham rad etiladi (har so'rovda tekshiriladi).

| Endpoint | Kim | Izoh |
|---|---|---|
| `POST /auth/kirish` | hamma (token kerak emas) | `{telefon, parol}` → tokenlar |
| `POST /auth/yangilash` | refresh token bilan | yangi access token |
| `POST /auth/chiqish` | kirgan har kim | `kirish_sessiyalari.bekor_qilingan` to'ldiriladi |
| `GET /auth/men` | kirgan har kim | o'z profili va roli. Flutter shu rol bo'yicha qaysi bosh sahifani ochishni hal qiladi |
| `PUT /auth/men/parol` | kirgan har kim | eski parol + yangi parol |

---

## 3. Jadvallar bo'yicha ruxsatlar matritsasi

Belgilar: **S** SELECT · **I** INSERT · **U** UPDATE · **D** DELETE · `—` ruxsat yo'q.

| Jadval | boshliq | boshqaruvchi | ishchi |
|---|---|---|---|
| `foydalanuvchilar` | S I U D¹ | S (faqat o'z bo'limlari ishchilari: `id`, `fio`, `bolim_id`) | S (faqat o'zi) |
| `bolimlar` | S I U D | S | S (faqat o'z bo'limi) |
| `boshqaruvchi_bolimlari` | S I U D | S (faqat o'zi) | — |
| `kirish_sessiyalari` | S D (istalgan foydalanuvchini majburan chiqarish) | o'ziniki | o'ziniki |
| `modellar`, `mahsulot_turlari`, `ranglar`, `razmerlar` | S I U D | S | S |
| `ishbay_narxlar` | S I U D | — | — |
| `mijozlar` | S I U D | S I | — |
| `buyurtmalar`, `buyurtma_tarkibi` | S I U D | S | — |
| `sotuvlar` | S I U D | S I; U D faqat o'zi bergan va bugungi; `narx`/`jami_summa` ko'rinmaydi | — |
| `ish_yozuvlari` | S I U D | S I U D (4.3 dagi shartlar bilan) | S (faqat o'ziniki, `narx`/`summa`siz) |
| `oylik_davrlari` | S I U D | — | S (faqat sanalar) |
| `oylik_hisoblari` | S I U D | — | S (faqat o'ziniki) |
| `oylik_tolovlari` | S I U D | — | S (faqat o'ziniki) |
| `matolar`, `yetkazib_beruvchilar` | S I U D | S I | — |
| `mato_harakatlari` | S I U D | S I (`tuzatish` dan tashqari); U D faqat o'zi yozgan va bugungi | — |
| `audit_jurnali` | S | — | — |

¹ `foydalanuvchilar` dan haqiqiy DELETE qilinmaydi (ishchining tarixi bor), o'rniga `faol = 0`.

**Asosiy tamoyil:** server Flutter'ga ishonmaydi. Rol va "kimniki" tekshiruvi har doim backendda, tokendagi `id` bo'yicha qilinadi. `ishchi_id` (worker endpointlarida), `yozgan_id`, `bergan_id`, `yaratgan_id`, `tolagan_id`, `yopgan_id` va `narx` (ish yozuvida) maydonlarini klient yubormaydi, ularni server o'zi qo'yadi.

---

## 4. Endpointlar bo'yicha batafsil

### 4.1 Бошлиқ: бош саҳифа (5-ekran)

| Endpoint | boshliq | boshqaruvchi | ishchi | Ma'lumot manbai |
|---|---|---|---|---|
| `GET /panel/boshliq?sana=` | ✅ | ❌ 403 | ❌ 403 | `v_kunlik_bolim_jami` (Бичув 220, Аверлок 190...), `v_buyurtma_holati` (Заказ 340/1000, 34%), "Сотувга 90" = `sotuvlar` yig'indisi |

### 4.2 Бошқарувчи: бош саҳифа (2-ekran)

| Endpoint | boshliq | boshqaruvchi | ishchi | Izoh |
|---|---|---|---|---|
| `GET /panel/boshqaruvchi` | ✅ | ✅ | ❌ | "Бугун ёзганларим: 6 ёзув · 180 дона" = `ish_yozuvlari WHERE yozgan_id = men AND sana = bugun` |

### 4.3 Иш ёзиш (3-ekran) va Бўлим ичи (4-ekran)

| Endpoint | boshliq | boshqaruvchi | ishchi |
|---|---|---|---|
| `GET /malumotnomalar` (modellar, turlar, ranglar, razmerlar) | ✅ | ✅ | ✅ |
| `GET /bolimlar/{id}/ishchilar` (kimga yozish) | ✅ hamma bo'lim | ✅ faqat `boshqaruvchi_bolimlari` dagi bo'limlar | ❌ |
| `POST /ish-yozuvlari` | ✅ | ✅ shartli | ❌ |
| `GET /ish-yozuvlari?sana=&bolim_id=` | ✅ hammasi | ✅ faqat o'z bo'limlari | ✅ faqat `ishchi_id = men` |
| `GET /ish-yozuvlari/bugun-yozganlarim` | ✅ | ✅ `yozgan_id = men` | ❌ |
| `GET /bolimlar/{id}/bugun` ("Тикув бўлими: 150 дона · 5 та ишчи") | ✅ | ✅ faqat o'z bo'limi | ❌ |
| `PUT /ish-yozuvlari/{id}` | ✅ (davr ochiq bo'lsa) | ✅ shartli | ❌ |
| `DELETE /ish-yozuvlari/{id}` (soft delete: `ochirilgan`) | ✅ (davr ochiq bo'lsa) | ✅ shartli | ❌ |

**Boshqaruvchi uchun shartlar:**
- `bolim_id` uning `boshqaruvchi_bolimlari` ro'yxatida bo'lishi kerak, aks holda **403**.
- Tanlangan `ishchi_id` haqiqatan `rol = 'ishchi'` va `faol = 1` bo'lishi kerak.
- `yozgan_id` = token egasi (server qo'yadi).
- `narx` ni klient yubormaydi: server `ishbay_narxlar` dan (model + tur + bo'lim, sana bo'yicha) o'zi topadi. Boshqaruvchi narxni **ko'rmaydi** va o'zgartira olmaydi.
- `sana` faqat **bugun** bo'ladi (kerak bo'lsa "bugun yoki kecha" deb sozlanadi).
- PUT/DELETE faqat `yozgan_id = men` **va** `sana = bugun` bo'lsa. Kechagi yozuvni faqat boshliq tuzatadi.
- Yozuv tushadigan `oylik_davrlari.holat = 'yopiq'` bo'lsa, hech kim (boshliq ham) o'zgartira olmaydi. Avval boshliq davrni qayta ochishi kerak.

### 4.4 Ойлик (6-ekran)

| Endpoint | boshliq | boshqaruvchi | ishchi |
|---|---|---|---|
| `GET /oylik/davrlar` | ✅ | ❌ | ✅ (faqat sanalar) |
| `POST /oylik/davrlar` (16–30 ноябрь) | ✅ | ❌ | ❌ |
| `GET /oylik/davrlar/{id}` (Жами тўланади 1 140 000, ro'yxat) | ✅ hamma ishchilar | ❌ | ✅ faqat o'z qatori (`v_oylik_hisobot WHERE ishchi_id = men`) |
| `PUT /oylik/davrlar/{id}/yopish` va `/ochish` | ✅ | ❌ | ❌ |
| `PUT /oylik/hisoblar/{id}` (bonus, jarima) | ✅ | ❌ | ❌ |
| `POST /oylik/tolovlar` ("Тўланди") | ✅ | ❌ | ❌ |
| `DELETE /oylik/tolovlar/{id}` (xato to'lov) | ✅ (audit'ga yoziladi) | ❌ | ❌ |
| `GET /oylik/davrlar/{id}/excel` ("EXCELГА ЮКЛАШ") | ✅ | ❌ | ❌ |
| `GET/POST/PUT /ishbay-narxlar` | ✅ | ❌ | ❌ |
| `GET /men/oylik` | ✅ | ❌ | ✅ o'z hisoblangan / to'langan / qoldiq summasi |

### 4.5 Омбор: мато келди (7-ekran)

| Endpoint | boshliq | boshqaruvchi | ishchi |
|---|---|---|---|
| `GET /matolar`, `GET /ombor/mato-qoldigi` ("Омборда бор: Футер 3-ип 340 кг") | ✅ | ✅ | ❌ |
| `POST /matolar` (yangi mato turi) | ✅ | ✅ | ❌ |
| `PUT/DELETE /matolar/{id}` | ✅ | ❌ | ❌ |
| `POST /ombor/mato-kirim` (Қайси мато · Неча кг · 1 кг нархи → 5 400 000) | ✅ | ✅ | ❌ |
| `POST /ombor/brak` ("Брак ёзиш") | ✅ | ✅ | ❌ |
| `POST /ombor/bichuvga` (bichuvga berildi) | ✅ | ✅ | ❌ |
| `POST /ombor/tuzatish` (inventarizatsiya) | ✅ | ❌ | ❌ |
| `GET /ombor/mato-harakatlari` (tarix) | ✅ hammasi | ✅ faqat o'zi yozganlar | ❌ |
| `PUT/DELETE /ombor/mato-harakatlari/{id}` | ✅ | ✅ faqat o'ziniki va bugungi | ❌ |
| `GET/POST /yetkazib-beruvchilar` | ✅ | ✅ (PUT/DELETE faqat boshliq) | ❌ |

Qoida: `bichuvga` yoki `brak` miqdori `v_mato_qoldigi.qoldiq` dan ko'p bo'lsa **400** qaytariladi. Tekshiruv va yozish bitta tranzaksiyada, `SELECT ... FOR UPDATE` bilan bajariladi.

### 4.6 Сотувга бериш (8-ekran)

| Endpoint | boshliq | boshqaruvchi | ishchi |
|---|---|---|---|
| `GET /ombor/tayyor-mahsulot?model_id=&tur_id=` ("Омборда: 60 та") | ✅ | ✅ | ❌ |
| `GET /mijozlar` | ✅ | ✅ | ❌ |
| `POST /mijozlar` ("Кимга берилди?" — yangi do'kon) | ✅ | ✅ | ❌ |
| `PUT/DELETE /mijozlar/{id}` | ✅ | ❌ | ❌ |
| `POST /sotuvlar` | ✅ | ✅ | ❌ |
| `GET /sotuvlar` | ✅ hammasi, narx bilan | ✅ faqat o'zi bergani, `narx`/`jami_summa`siz | ❌ |
| `PUT/DELETE /sotuvlar/{id}` | ✅ | ✅ faqat o'ziniki va bugungi | ❌ |

Qoida: `soni` > `v_tayyor_mahsulot_qoldigi.qoldiq` bo'lsa **400** ("Омборда етарли эмас"). `bergan_id` ni server qo'yadi.

### 4.7 Бошқарувчилар va foydalanuvchilar (Бошлиқ ekranidagi plitka)

| Endpoint | boshliq | boshqaruvchi | ishchi |
|---|---|---|---|
| `GET /foydalanuvchilar?rol=` | ✅ | ✅ faqat o'z bo'limlaridagi ishchilar (`id`, `fio`, `bolim_id`) | ❌ |
| `POST /foydalanuvchilar` (yangi boshqaruvchi yoki ishchi: telefon + parol) | ✅ | ❌ | ❌ |
| `PUT /foydalanuvchilar/{id}` (fio, telefon, rol, bo'lim) | ✅ | ❌ | ❌ |
| `PUT /foydalanuvchilar/{id}/parol` (parolni tiklash) | ✅ | ❌ | ❌ |
| `PUT /foydalanuvchilar/{id}/bloklash` (`faol = 0`) | ✅ (o'zini emas) | ❌ | ❌ |
| `DELETE /foydalanuvchilar/{id}` | ❌ hech kim: tarix bor, faqat bloklash | ❌ | ❌ |
| `PUT /foydalanuvchilar/{id}/bolimlar` (boshqaruvchiga bo'lim biriktirish) | ✅ | ❌ | ❌ |

Qo'shimcha: oxirgi faol `boshliq` bloklanmaydi va uning roli tushirilmaydi.

### 4.8 Buyurtmalar (Заказ) va ma'lumotnomalar

| Endpoint | boshliq | boshqaruvchi | ishchi |
|---|---|---|---|
| `GET /buyurtmalar`, `GET /buyurtmalar/{id}/holat` | ✅ | ✅ (o'qish) | ❌ |
| `POST/PUT/DELETE /buyurtmalar` | ✅ | ❌ | ❌ |
| `POST/PUT/DELETE` modellar, turlar, ranglar, razmerlar, bo'limlar | ✅ | ❌ | ❌ |

### 4.9 Hisobotlar va Excel

| Endpoint | boshliq | boshqaruvchi | ishchi |
|---|---|---|---|
| `GET /hisobotlar/ishlab-chiqarish?dan=&gacha=` | ✅ | ✅ faqat o'z bo'limlari | ❌ |
| `GET /hisobotlar/sotuv`, `/hisobotlar/mato` (pul summalari bilan) | ✅ | ❌ | ❌ |
| `GET /hisobotlar/*/excel` | ✅ | ❌ | ❌ |
| `GET /audit-jurnali` | ✅ | ❌ | ❌ |

### 4.10 Ishchi uchun

| Endpoint | Izoh |
|---|---|
| `GET /men/ish-yozuvlari?dan=&gacha=` | faqat `ishchi_id = men` |
| `GET /men/oylik` | o'z hisoblangan, to'langan va qoldiq summasi |

---

## 5. FastAPI'da yozilishi (namuna)

```python
# app/deps.py
from enum import Enum
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer

class Rol(str, Enum):
    boshliq = "boshliq"
    boshqaruvchi = "boshqaruvchi"
    ishchi = "ishchi"

oauth2 = OAuth2PasswordBearer(tokenUrl="/auth/kirish")

async def joriy_foydalanuvchi(token: str = Depends(oauth2), db=Depends(get_db)):
    payload = jwt_ochish(token)                       # muddati va imzosi tekshiriladi
    f = await db.get(Foydalanuvchi, int(payload["sub"]))
    if not f or not f.faol:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Сессия тугаган")
    return f

def rol_kerak(*rollar: Rol):
    async def tekshir(f=Depends(joriy_foydalanuvchi)):
        if f.rol not in rollar:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Рухсат йўқ")
        return f
    return tekshir

async def ruxsatli_bolimlar(db, f) -> set[int] | None:
    """boshliq uchun None (cheklovsiz), boshqaruvchi uchun o'z bo'limlari."""
    if f.rol == Rol.boshliq:
        return None
    rows = await db.execute(select(BoshqaruvchiBolim.bolim_id)
                            .where(BoshqaruvchiBolim.boshqaruvchi_id == f.id))
    return {r for (r,) in rows}
```

```python
# app/routers/ish_yozuvlari.py
@router.post("/ish-yozuvlari", status_code=201)
async def ish_yozish(body: IshYozuviIn, db=Depends(get_db),
                     f=Depends(rol_kerak(Rol.boshliq, Rol.boshqaruvchi))):
    ruxsat = await ruxsatli_bolimlar(db, f)
    if ruxsat is not None and body.bolim_id not in ruxsat:
        raise HTTPException(403, "Бу бўлимга ёзишга рухсат йўқ")
    if f.rol == Rol.boshqaruvchi and body.sana != date.today():
        raise HTTPException(400, "Фақат бугунги иш ёзилади")
    await davr_ochiqmi(db, body.sana)
    narx = await ishbay_narx_top(db, body.model_id, body.tur_id, body.bolim_id, body.sana)
    yozuv = IshYozuvi(**body.model_dump(), narx=narx, yozgan_id=f.id)
    db.add(yozuv)
    await audit_yoz(db, f, "qoshish", "ish_yozuvlari", yozuv)
    await db.commit()
    return yozuv

@router.get("/ish-yozuvlari")
async def ish_yozuvlari(sana: date, bolim_id: int | None = None,
                        db=Depends(get_db), f=Depends(joriy_foydalanuvchi)):
    q = select(IshYozuvi).where(IshYozuvi.sana == sana, IshYozuvi.ochirilgan.is_(None))
    if f.rol == Rol.ishchi:
        q = q.where(IshYozuvi.ishchi_id == f.id)                 # faqat o'ziniki
    elif f.rol == Rol.boshqaruvchi:
        q = q.where(IshYozuvi.bolim_id.in_(await ruxsatli_bolimlar(db, f)))
    if bolim_id:
        q = q.where(IshYozuvi.bolim_id == bolim_id)
    ...
```

**Javob sxemalari rolga qarab:** `SotuvBoshliqOut` (narx bilan) va `SotuvOut` (narxsiz) kabi ikki xil Pydantic model ishlating, shunda boshqaruvchiga narx tasodifan ham chiqmaydi. `IshYozuviOut` boshqaruvchi va ishchi uchun `narx`/`summa`siz bo'ladi. Ishchi o'z summasini faqat `/men/oylik` orqali ko'radi.

---

## 6. Xavfsizlik qoidalari (qisqa)

- HTTP status: token yo'q yoki eskirgan → **401**; rol to'g'ri kelmaydi → **403**; boshqa birovning yozuvi ID bo'yicha so'ralsa, mavjudligini oshkor qilmaslik uchun **404**.
- Barcha yozish amallari (`qoshish`, `ozgartirish`, `ochirish`, `tolov`, `eksport`) va `kirish`/`chiqish` `audit_jurnali` ga yoziladi: kim, qachon, eski va yangi qiymat.
- MySQL'da API uchun alohida foydalanuvchi: `GRANT SELECT, INSERT, UPDATE, DELETE ON mini_boss.* TO 'mini_boss_api'@'%'`. `DROP`, `ALTER`, `GRANT` berilmaydi. `audit_jurnali` uchun `UPDATE`, `DELETE` ham olib qo'yilsa yaxshi.
- Pul va miqdor hisoblari (`summa`, `jami_summa`, qoldiqlar) bazada yoki serverda hisoblanadi, klientdan kelgan summa qabul qilinmaydi.
- `/auth/kirish` ga bir IP'dan daqiqasiga 10 tadan ortiq urinish bo'lmasin (rate limit).
