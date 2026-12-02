# Flutter ilovasi uchun qo'llanma (mini BOSS API)

Bu hujjat telefon (Android/iOS) va kompyuter (Windows) ilovasini backendga ulash uchun.
Barcha JSON namunalari **haqiqiy serverdan** olingan. To'liq ro'yxat: server `DEBUG=true` bo'lsa `/docs`,
yoki server ishlamasa ham — `docs/openapi.json` (116 endpoint; https://editor.swagger.io ga tashlab ko'rish yoki
`openapi-generator` bilan Dart modellarini yaratish mumkin).

**Mundarija:** 1. Asosiy qoidalar · 2. Login va tokenlar · 3. Xatolar · 4. Ekranlar → endpointlar ·
5. Ish yozish va sotuv · 6. Rasmlar · 7. Excel · 8. Offline rejim · 9. Real-time · 10. Tekshiruv ro'yxati

Tavsiya etilgan paketlar: `dio`, `flutter_secure_storage`, `uuid`, `decimal`, `drift` (yoki `sqflite`),
`web_socket_channel`, `cached_network_image`, `connectivity_plus`, `image_picker`.

---

## 1. Asosiy qoidalar

| Narsa | Qoida |
|---|---|
| Manzil | Hozir noutbukda: `http://<noutbuk IP>:8000`. Keyin serverda: `https://...` |
| Sarlavha | Har so'rovda (logindan tashqari): `Authorization: Bearer <access_token>` |
| Format | JSON, UTF-8. Rasm yuklash — `multipart/form-data` |
| **Vaqt** | `"2026-12-02T03:16:38Z"` — **UTC**. Ko'rsatishda: `DateTime.parse(s).toLocal()` |
| **Sana** | `"2026-12-02"` (`sana`, `muddat`...) — Toshkent bo'yicha **kalendar kuni**. Vaqt zonasiga o'girmang |
| **Pul** | `"90000.00"` — **matn** ko'rinishida. `Decimal.parse(...)` bilan o'qing, `double` ishlatmang |
| Miqdor (mato) | `"340.000"` — matn, `Decimal` |
| Xabarlar | Server xatolari kirill yozuvida (`detail`) — foydalanuvchiga to'g'ridan-to'g'ri ko'rsatsa bo'ladi |
| ID'lar | Butun son. Offline yozuvlar uchun ilova o'zi `uuid` (v4) yaratadi |

```dart
final summa = Decimal.parse(json['summa'] as String);
final vaqt  = DateTime.parse(json['yaratilgan'] as String).toLocal();   // "…Z" → mahalliy vaqt
final sana  = DateTime.parse(json['sana'] as String);                   // faqat kun, o'girmang
```

---

## 2. Login va tokenlar

### Kirish
`POST /auth/kirish` — login = telefon raqami (`+998XXXXXXXXX`).
```json
// so'rov
{"telefon": "+998901110002", "parol": "Parol_12345", "qurilma": "Samsung A52"}
// javob 200
{
  "access_token": "eyJhbGciOiJIUzI1NiIs...",
  "refresh_token": "sTB6TWCj6AenA6FK59ZV...",
  "token_type": "bearer",
  "access_muddat_soniya": 1800,
  "rol": "admin"
}
```
- `qurilma` — qurilma nomi (bos "Mening sessiyalarim"da ko'radi).
- `rol` bo'yicha bosh sahifa tanlanadi: `bos`, `admin`, `boshqaruvchi`, `sotuvchi` (4-bo'lim). Tikuvchi kira olmaydi.
- Tokenlarni **`flutter_secure_storage`**da saqlang (`SharedPreferences` emas).
- Kirish ekranidagi "Ҳисобингизни танланг" plitkalari: oxirgi kirganlarning **telefon va ismini** qurilmada saqlang
  (parolni emas). Server foydalanuvchilar ro'yxatini bermaydi.

### Tokenlar
| Token | Muddati | Qachon ishlatiladi |
|---|---|---|
| access | 30 daqiqa | har bir so'rovda |
| refresh | 30 kun | faqat `POST /auth/yangilash` uchun |

`POST /auth/yangilash` → `{"refresh_token": "..."}` → yangi **ikkala** token. Refresh token **har safar almashadi**:
eski refresh qayta ishlatilsa 401. Shuning uchun:
1. Yangi refresh tokenni **darhol** saqlang.
2. Bir vaqtda faqat **bitta** yangilash so'rovi ketsin (bir nechta so'rov bir paytda 401 olsa ham).

```dart
/// 401 bo'lsa tokenni BIR MARTA yangilab, so'rovni qaytaradi. QueuedInterceptor so'rovlarni navbatga qo'yadi,
/// shuning uchun bir vaqtda faqat bitta yangilash ketadi.
class AuthInterceptor extends QueuedInterceptor {
  AuthInterceptor(this.dio, this.saqlash, this.chiqarish);
  final Dio dio;                       // asosiy Dio
  final TokenSaqlash saqlash;          // flutter_secure_storage o'rami
  final void Function() chiqarish;     // login ekraniga qaytarish
  late final Dio _toza = Dio(BaseOptions(baseUrl: dio.options.baseUrl));  // interceptorsiz

  @override
  Future<void> onRequest(RequestOptions o, RequestInterceptorHandler h) async {
    final t = await saqlash.access();
    if (t != null) o.headers['Authorization'] = 'Bearer $t';
    h.next(o);
  }

  @override
  Future<void> onError(DioException e, ErrorInterceptorHandler h) async {
    final o = e.requestOptions;
    if (e.response?.statusCode != 401 || o.path.startsWith('/auth/') || o.extra['qayta'] == true) {
      return h.next(e);
    }
    final yuborilgan = o.headers['Authorization'];
    final hozirgi = 'Bearer ${await saqlash.access()}';
    if (yuborilgan == hozirgi) {                    // boshqa so'rov hali yangilamagan bo'lsa — yangilaymiz
      try {
        final r = await _toza.post('/auth/yangilash', data: {'refresh_token': await saqlash.refresh()});
        await saqlash.yoz(r.data['access_token'], r.data['refresh_token']);
      } catch (_) {
        await saqlash.tozala();
        chiqarish();
        return h.next(e);
      }
    }
    o.extra['qayta'] = true;
    o.headers['Authorization'] = 'Bearer ${await saqlash.access()}';
    try {
      h.resolve(await dio.fetch(o));
    } on DioException catch (x) {
      h.next(x);
    }
  }
}
```

### Boshqa
| Endpoint | Ma'nosi |
|---|---|
| `GET /auth/men` | o'z profili (`rol`, `fio`, `ism`, `familiya`, `tugilgan_sana`, `manzil`, `qoshimcha_telefon`, `telefon`, `bolim_id`, `rasm_url`, sotuvchida `belgilangan_oylik`) |
| `PUT /auth/men` | o'z profilini o'zgartirish: `{"ism": "Малика", "familiya": "Каримова", "fio": "Каримова Малика", "tugilgan_sana": "1995-03-08", "manzil": "...", "qoshimcha_telefon": "+998901234567"}` — istalgan qismi. `fio`dan boshqa hammasi ixtiyoriy, `null` yuborilsa tozalanadi. **Telefon, rol, bo'lim, oylikni yuborsa 422** — ularni faqat bos o'zgartiradi |
| `PUT /auth/men/rasm` · `DELETE /auth/men/rasm` | o'z profil rasmi (6-bo'limdagidek, maydon `fayl`) |
| `POST /auth/chiqish` | chiqish (shu qurilma). Keyin lokal bazani tozalang |
| `PUT /auth/men/parol` | `{"eski_parol": "...", "yangi_parol": "..."}` (kamida 8 belgi). Boshqa qurilmalar chiqarib yuboriladi |
| `GET /auth/men/sessiyalar` | qaysi qurilmalardan kirilgan |

### PIN kod (ilovani tez ochish)

PIN **faqat qurilmada** saqlanadi, serverga yuborilmaydi va backend'da uning endpointi yo'q. Sababi: ilova internetsiz ham ochilishi kerak;
4 xonali PIN serverda bo'lsa, taxmin qilib topish oson bo'lardi. Asosiy himoya — telefon + parol va tokenlar.

1. Birinchi kirish: telefon + parol → tokenlar saqlanadi → "PIN o'rnating" (4–6 raqam, ikki marta).
2. PIN o'zi emas, uning **hash**i (masalan, tasodifiy tuz + SHA-256 yoki `cryptography` PBKDF2) `flutter_secure_storage`da saqlanadi.
3. Ilova ochilganda / fondan qaytganda (masalan, 5 daqiqadan keyin) PIN so'raladi. Ixtiyoriy: `local_auth` bilan barmoq izi / Face ID.
4. **5 marta xato PIN** → `POST /auth/chiqish` (internet bo'lsa), tokenlar, PIN va lokal baza o'chiriladi → qayta telefon + parol.
5. "PIN'ni unutdim" → xuddi shunday: chiqish va telefon + parol bilan qayta kirish. Parolni unutsa — bos `PUT /foydalanuvchilar/{id}/parol` bilan tiklaydi.
6. PIN token muddatini uzaytirmaydi: refresh token 30 kunda tugasa, baribir parol so'raladi.

> ⚠️ Bitta qurilmada **boshqa foydalanuvchi** kirsa, lokal bazani va sinxron kursorini **to'liq tozalang**:
> har bir rol boshqa ma'lumot ko'radi (masalan, bosning narxlari sotuvchining telefonida qolib ketmasin).

---

## 3. Xatolar

Hamma xatoda `detail` bor:
```json
{"detail": "Омборда етарли эмас: бор 20 та, сўралди 500 та"}
```
Faqat **422** da `detail` — ro'yxat (inglizcha, maydon bo'yicha). Bu dasturchi xatosi: foydalanuvchiga umumiy xabar ko'rsating, logga yozing.
```json
{"detail": [
  {"type": "greater_than", "loc": ["body", "soni"], "msg": "Input should be greater than 0", "input": 0, "ctx": {"gt": 0}},
  {"type": "extra_forbidden", "loc": ["body", "narx"], "msg": "Extra inputs are not permitted", "input": 999}
]}
```

| Kod | Ma'nosi | Ilova nima qiladi |
|---|---|---|
| 200 / 201 / 204 | bajarildi | — |
| **400** | qoida buzildi (omborda yetmaydi, davr yopiq...) | `detail`ni ko'rsating |
| **401** | token yo'q/eskirgan, sessiya yopilgan | tokenni yangilang (2-bo'lim); bo'lmasa login |
| **403** | ruxsat yo'q ("Нархни фақат бос киритади", "Фақат бугунги...") | `detail`ni ko'rsating |
| 404 | topilmadi (yoki begona yozuv — ataylab 404) | "Топилмади" |
| **409** | takroriy (shu nomli model/mijoz bor, o'chirib bo'lmaydi) | `detail`ni ko'rsating |
| 413 | fayl/so'rov juda katta | "Ҳажм катта" |
| 422 | noto'g'ri ma'lumot (yuqorida) | umumiy xabar + log |
| **423** | 5 marta xato parol, 15 daqiqa bloklangan | `detail`ni ko'rsating |
| **429** | juda ko'p urinish | `Retry-After` soniya kuting |
| 500 | server xatosi (`xato_id` bilan) | `detail` + `xato_id`ni ko'rsating (adminga aytish uchun) |
| **503** | baza vaqtincha ishlamayapti | keyinroq qayta urining; offline navbat saqlanadi |

---

## 4. Ekranlar → endpointlar

### Hamma uchun
| Ekran | Endpoint |
|---|---|
| Kirish | `POST /auth/kirish` |
| Ma'lumotnomalar (model, tur, rang, razmer — tanlash ro'yxatlari) | `GET /malumotnomalar` (hammasi bittada) yoki sinxron orqali |

### bos (Бошлиқ)
| Ekran | Endpoint |
|---|---|
| Bosh sahifa ("Бичув 220", "Заказ 340/1000", "Сотувга 90") | `GET /panel/bos?sana=` |
| Xodimlar / Бошқарувчилар | `/foydalanuvchilar` (+ `/parol`, `/bloklash`, `/faollashtirish`, `/chiqarish`, `/bolimlar`, `/rasm`). Tikuvchi qo'shish: `{"fio", "rol": "tikuvchi", "bolim_id"}` — **parolsiz**, telefon ixtiyoriy |
| Bo'limlar | `/bolimlar` |
| Ishbay narxlar | `/ishbay-narxlar` |
| Ойлик | `/oylik/davrlar`, `/oylik/davrlar/{id}` (jadval), `/yopish`, `/ochish`, `PUT /oylik/hisoblar/{id}` (bonus/jarima), `POST /oylik/tolovlar` ("Тўланди") |
| Заказ | `/buyurtmalar` |
| Ombor, mato | `/matolar`, `/ombor/mato-qoldigi`, `/ombor/tuzatish` (inventarizatsiya), `/ombor/mato-harakatlari` |
| Hisobotlar | `/hisobotlar/ishlab-chiqarish`, `/hisobotlar/sotuv`, `/hisobotlar/mato` |
| EXCELГА ЮКЛАШ | `.../excel` (7-bo'lim) |
| Kim nima qildi | `GET /audit-jurnali` (`?amal=kirish_xato` — kim parol terib ko'rgan) |

### admin (Асосий бошқарувчи)
Boshqaruvchi ekranlarining hammasi (pastda) + kuzatish. Bo'lim cheklovi yo'q, ish yozuvlarida `narx`/`summa` keladi.
| Ekran | Endpoint |
|---|---|
| Bosh sahifa (hamma bo'limlar, summa bilan) | `GET /panel/admin` |
| Бошқарувчилар бугун ("Дилфуза: 6 ёзув · 180 дона") | `GET /ish-yozuvlari/yozuvchilar?sana=` (hech narsa yozmagan ham 0 bilan) |
| Бошқарувчи ёзганлари (batafsil) | `GET /ish-yozuvlari?sana=&yozgan_id=` |
| Xatoni tuzatish | `PUT /ish-yozuvlari/{id}`, `DELETE /ish-yozuvlari/{id}` (istalgan sana; yopilgan oylik davridan tashqari) |
| Ishbay narxlar (faqat ko'rish) | `GET /ishbay-narxlar` |
| Hisobot | `GET /hisobotlar/ishlab-chiqarish` (summa bilan) |
| Xodimlar (qisqa, telefonsiz) | `GET /foydalanuvchilar?rol=boshqaruvchi` / `?rol=tikuvchi` |

### boshqaruvchi (Бошқарувчи)
| Ekran | Endpoint |
|---|---|
| Bosh sahifa ("Бугун ёзганларим: 6 ёзув · 180 дона") | `GET /panel/admin` |
| Иш ёзиш | `GET /bolimlar` → `GET /bolimlar/{id}/ishchilar` → `POST /ish-yozuvlari` (5-bo'lim) |
| Бўлим ичи ("Тикув: 150 дона · 5 та ишчи") | `GET /bolimlar/{id}/bugun` |
| Мато келди / Брак / Бичувга | `POST /ombor/mato-kirim`, `/ombor/brak`, `/ombor/bichuvga`, `GET /ombor/mato-qoldigi` |
| Сотувга бериш | sotuvchi bilan bir xil |

### sotuvchi
| Ekran | Endpoint |
|---|---|
| Bosh sahifa (bugun nechta berdim) | `GET /panel/sotuvchi` |
| Сотувга бериш | `GET /ombor/tayyor-mahsulot` ("Омборда: 60 та"), `GET/POST /mijozlar`, `POST /sotuvlar` |
| Mening sotuvlarim | `GET /sotuvlar` (narxsiz) |
| Заказлар | `GET /buyurtmalar` |
| Ойлигим | `GET /men/oylik` |

### tikuvchi
Ilovaga **kirmaydi**: login qilsa `401`. Tikuvchi uchun ekran kerak emas.

Ish narxi/summasi faqat bos va adminga, sotuv narxi faqat bosga keladi; boshqalarda bu maydonlar
**umuman bo'lmaydi** (null emas, yo'q). Rol `GET /auth/men` dagi `rol` maydonidan olinadi:
`bos` · `admin` · `boshqaruvchi` · `sotuvchi`.

---

## 5. Ish yozish va sotuv (asosiy oqimlar)

### Иш ёзиш (boshqaruvchi, admin)
1. `GET /malumotnomalar` — model/tur/rang/razmer (keshda saqlang).
2. `GET /bolimlar/{bolim_id}/ishchilar` — kimga yozish:
   ```json
   [{"id": 330, "fio": "Малика Каримова", "bolim_id": 114, "rasm_url": null, "rasm_kichik_url": null}]
   ```
3. `POST /ish-yozuvlari` — `uuid`ni **ilova yaratadi** (`Uuid().v4()`), takror yuborilsa ikki marta yozilmaydi:
   ```json
   {"uuid": "44bdf8ce-7903-4c74-8066-43ed40c388ff", "ishchi_id": 330, "bolim_id": 114, "model_id": 90,
    "tur_id": 45, "rang_id": 33, "razmer_id": 25, "soni": 60, "izoh": "Ёқаси тикилди"}
   ```
   Javob 201 (adminga narxsiz):
   ```json
   {"id": 118, "uuid": "44bdf8ce-...", "sana": "2026-12-02", "ishchi_id": 330, "bolim_id": 114, "buyurtma_id": null,
    "model_id": 90, "tur_id": 45, "rang_id": 33, "razmer_id": 25, "soni": 60, "yozgan_id": 328,
    "izoh": "Ёқаси тикилди", "yaratilgan": "2026-12-02T03:16:38Z", "yangilangan": "2026-12-02T03:16:38Z"}
   ```
- `narx`, `yozgan_id`, `sana`ni yubormang (yuborilsa 422). Server o'zi qo'yadi.
- Ixtiyoriy: `buyurtma_id` — qaysi zakaz uchun.
- Admin faqat **bugungi** yozuvni o'zgartira/o'chira oladi (`PUT/DELETE /ish-yozuvlari/{id}`).

### Сотувга бериш (sotuvchi)
1. `GET /ombor/tayyor-mahsulot?model_id=90` — omborda nechta:
   ```json
   [{"model_id": 90, "tur_id": 45, "rang_id": 33, "razmer_id": 25, "kirim": 60, "sotilgan": 0, "qoldiq": 60}]
   ```
2. "Кимга берилди?" — `GET /mijozlar?qidiruv=чил` yoki yangi: `POST /mijozlar {"uuid": "...", "nomi": "..."}`.
3. `POST /sotuvlar`:
   ```json
   {"uuid": "9f7a2bbc-...", "model_id": 90, "tur_id": 45, "rang_id": 33, "razmer_id": 25, "soni": 40,
    "mijoz_id": 12, "izoh": "Нақд"}
   ```
   Omborda yetmasa — 400: `{"detail": "Омборда етарли эмас: бор 20 та, сўралди 500 та"}`.
   Narx yuborilsa — 403: `{"detail": "Нархни фақат бос киритади"}`.
- Zakaz bo'yicha bersa: `buyurtma_id` (mijoz buyurtmadan avtomatik qo'yiladi).

---

## 6. Rasmlar

Model (mahsulot), mato va xodim (profil rasmi)da bittadan rasm. Javobda:
```json
{"id": 90, "nomi": "Футболка Classic", "rasm_url": "/rasmlar/modellar/5HJy...webp", "rasm_kichik_url": "/rasmlar/modellar/5HJy..._kichik.webp"}
```
- Ro'yxatlarda `rasm_kichik_url` (400px), ochilganda `rasm_url` (1600px).
- Rasm ham **token bilan** olinadi. URL o'zgarmaydi — keshlash mumkin:
  ```dart
  CachedNetworkImage(
    imageUrl: baseUrl + model.rasmKichikUrl!,
    httpHeaders: {'Authorization': 'Bearer $accessToken'},
  )
  ```
- Yuklash (bos: model, istalgan xodim `PUT /foydalanuvchilar/{id}/rasm`; bos/admin/boshqaruvchi: mato; har kim: o'zi `PUT /auth/men/rasm`). Maydon nomi **`fayl`**, JPG/PNG/WEBP, 5 MB gacha:
  ```dart
  final rasm = await ImagePicker().pickImage(source: ImageSource.camera, maxWidth: 1600, imageQuality: 85);
  await dio.put('/matolar/$id/rasm', data: FormData.fromMap({
    'fayl': await MultipartFile.fromFile(rasm!.path, filename: 'rasm.jpg'),
  }));
  ```
  O'chirish: `DELETE /matolar/{id}/rasm`. Rasm yuklash **internet talab qiladi** (offline navbatga kirmaydi):
  internet yo'q bo'lsa, faylni qurilmada saqlab, keyin yuboring.

---

## 7. Excel (faqat bos)

`/hisobotlar/ishlab-chiqarish/excel`, `/hisobotlar/sotuv/excel`, `/hisobotlar/mato/excel` (`?dan=2026-12-01&gacha=2026-12-31`),
`/oylik/davrlar/{id}/excel`.
```dart
final r = await dio.get(yol, options: Options(responseType: ResponseType.bytes));
final nom = RegExp(r"filename\*=UTF-8''(.+)").firstMatch(r.headers.value('content-disposition') ?? '')?.group(1) ?? 'hisobot.xlsx';
final fayl = File('${(await getApplicationDocumentsDirectory()).path}/${Uri.decodeComponent(nom)}');
await fayl.writeAsBytes(r.data);
await OpenFilex.open(fayl.path);
```

---

## 8. Offline rejim

```
Internet BOR:   /ws ga ulanib turadi → "ozgarish" signali → GET /sync/pull
Internet YO'Q:  amallar lokal bazaga + "navbat" (outbox) jadvaliga yoziladi
Internet KELDI: 1) POST /sync/push (navbat)   2) GET /sync/pull
```

### Lokal baza
- Serverdagi har bir jadval uchun lokal jadval (`id` — server id, `uuid` — ilova yaratgan).
- Offline yaratilgan yozuvning server `id`si hali yo'q: lokal kalit sifatida **`uuid`** ishlating.
- `navbat` jadvali: `id` (uuid), `usul`, `yol`, `malumot` (JSON), `holat` (`kutmoqda` / `rad_etildi`), `xato`, `vaqt`.

### Offline'da nima qilsa bo'ladi
| Amal | `usul` + `yol` |
|---|---|
| Yangi mijoz | `POST /mijozlar` |
| Sotuv, tuzatish, o'chirish | `POST /sotuvlar`, `PUT/DELETE /sotuvlar/{id}` |
| Ish yozuvi, tuzatish, o'chirish | `POST /ish-yozuvlari`, `PUT/DELETE /ish-yozuvlari/{id}` |
| Mato kirim / bichuvga / brak | `POST /ombor/mato-kirim`, `/ombor/bichuvga`, `/ombor/brak`, `PUT/DELETE /ombor/mato-harakatlari/{id}` |

Boshqa hamma narsa (xodimlar, narxlar, oylik, buyurtma, rasm) — **faqat internet bilan**.

Qoidalar:
- Har bir yangi yozuvga ilova **`uuid`** qo'yadi — takror yuborilsa server ikki marta yozmaydi.
- Offline yaratilgan **mijozga** offline sotuv: `mijoz_id` o'rniga **`"mijoz_uuid"`**.
- Hali yuborilmagan yozuvni tahrirlash: navbatdagi `malumot`ning o'zini o'zgartiring (`PUT /.../{id}` uchun server id kerak).
- Admin/sotuvchi offline yozgan amal **3 kungacha** orqaga sana bilan qabul qilinadi. Undan eski — rad etiladi.

### Yuborish: `POST /sync/push`
Tartib bilan (eng eskisi birinchi), bir so'rovda **200 tagacha**:
```json
{"amallar": [
  {"id": "q1", "usul": "POST", "yol": "/mijozlar", "malumot": {"uuid": "d2266116-...", "nomi": "Чилонзор дўкони"}},
  {"id": "q2", "usul": "POST", "yol": "/sotuvlar", "malumot": {"uuid": "48e4bea2-...", "model_id": 90, "tur_id": 45,
     "rang_id": 33, "razmer_id": 25, "soni": 10, "mijoz_uuid": "d2266116-..."}},
  {"id": "q3", "usul": "POST", "yol": "/sotuvlar", "malumot": {"uuid": "b14f79f7-...", "model_id": 90, "tur_id": 45,
     "rang_id": 33, "razmer_id": 25, "soni": 100}}
]}
```
Javob — har bir amalga alohida:
```json
{"natijalar": [
  {"id": "q1", "holat": "ok", "status_code": 201, "javob": {"id": 42, "uuid": "d2266116-...", "nomi": "Чилонзор дўкони", "...": "..."}},
  {"id": "q2", "holat": "ok", "status_code": 201, "javob": {"id": 45, "mijoz_id": 42, "sana": "2026-12-02", "...": "..."}},
  {"id": "q3", "holat": "rad_etildi", "status_code": 400, "javob": {"detail": "Омборда етарли эмас: бор 10 та, сўралди 100 та"}}
]}
```
| `holat` | Ilova nima qiladi |
|---|---|
| `ok` | navbatdan o'chiring; `javob` bilan lokal yozuvni yangilang (endi server `id`si bor) |
| `rad_etildi` | **qayta yubormang**. "Юборилмаганлар" ekranida `detail`ni ko'rsating, foydalanuvchi tuzatsin yoki o'chirsin |
| `xato` | navbatda qoldiring, keyinroq qayta yuboring |

So'rovning o'zi muvaffaqiyatsiz bo'lsa (internet uzildi, 503) — hamma narsa navbatda qoladi, keyin **xuddi shu** navbat qayta yuboriladi (uuid tufayli xavfsiz).

### Olish: `GET /sync/pull?kursor=...`
```json
{
  "server_vaqti": "2026-12-02T03:16:38Z",
  "keyingi_kursor": "eyJ0IjoiMjAyNi0xMi0wMlQwMzoxNTozOCIsInAiOnt9LCJrIjpudWxsfQ",
  "yana_bor": false,
  "jadvallar": {
    "modellar": [{"id": 90, "nomi": "Футболка Classic", "faol": true, "...": "..."}],
    "ish_yozuvlari": [{"id": 118, "uuid": "44bdf8ce-...", "soni": 60, "ochirilgan": null, "...": "..."}]
  },
  "ochirilganlar": {"modellar": [35]}
}
```
- Birinchi marta `kursor`siz. Keyin javobdagi **`keyingi_kursor`ni o'zgartirmasdan** saqlang va keyingi safar yuboring.
- Har bir yozuvni **id bo'yicha upsert** qiling (bir yozuv ikki marta kelishi mumkin — bu normal).
- `ochirilgan` to'ldirilgan bo'lsa — lokal yozuvni o'chiring. `ochirilganlar` — butunlay o'chirilgan id'lar.
- `faol: false` — ro'yxatlarda ko'rsatmang (tarix uchun saqlang).
- `yana_bor: true` — darhol yana so'rang. Yangi sahifada faqat tugamagan jadvallar keladi.
- Birinchi sinxronda sotuv/ish/mato tarixi oxirgi **60 kunlik**.

```dart
Future<void> pull() async {
  String? kursor = await meta.oqi('kursor');
  while (true) {
    final r = await dio.get('/sync/pull', queryParameters: {if (kursor != null) 'kursor': kursor});
    final d = r.data as Map<String, dynamic>;
    await lokal.transaction(() async {
      for (final e in (d['jadvallar'] as Map<String, dynamic>).entries) {
        for (final y in (e.value as List).cast<Map<String, dynamic>>()) {
          y['ochirilgan'] != null ? await lokal.ochir(e.key, y['id']) : await lokal.upsert(e.key, y);
        }
      }
      for (final e in (d['ochirilganlar'] as Map<String, dynamic>).entries) {
        for (final id in (e.value as List)) { await lokal.ochir(e.key, id as int); }
      }
      kursor = d['keyingi_kursor'] as String;
      await meta.yoz('kursor', kursor!);          // ma'lumot bilan bir tranzaksiyada
    });
    if (d['yana_bor'] != true) break;
  }
}
```

---

## 9. Real-time (WebSocket)

`ws://<server>/ws?token=<access_token>` (HTTPS serverda `wss://`). Yoki `Authorization: Bearer` sarlavhasi (mobil/desktop).
| Xabar | Ma'nosi |
|---|---|
| `{"tur": "salom", "rol": "admin"}` | ulandi |
| `{"tur": "ozgarish", "jadvallar": ["sotuvlar"]}` | kimdir o'zgartirdi → `GET /sync/pull` |
| `"pong"` | ilova yuborgan `"ping"`ga javob |

- Signal ichida ma'lumot **yo'q** — faqat jadval nomi; ma'lumotni `/sync/pull` beradi (o'z huquqi doirasida).
- Har 30 soniyada `"ping"` yuboring (ulanish tirikligini bilish uchun).
- Ulanish **4001** kod bilan yopilsa — token eskirgan: tokenni yangilab, qayta ulaning.
- Boshqa sabab bilan uzilsa — 1, 2, 4, 8... (30 soniyagacha) kutib qayta ulaning.
- Bir nechta signal ketma-ket kelsa, `pull`ni 1–2 soniya kechiktirib bitta qiling (debounce).

```dart
void ulan() async {
  final t = await saqlash.access();
  final ch = WebSocketChannel.connect(Uri.parse('$wsBase/ws?token=$t'));
  final ping = Timer.periodic(const Duration(seconds: 30), (_) => ch.sink.add('ping'));
  ch.stream.listen(
    (m) {
      if (m == 'pong') return;
      final d = jsonDecode(m as String);
      if (d['tur'] == 'ozgarish') kechiktirib(pull);
    },
    onDone: () async {
      ping.cancel();
      if (ch.closeCode == 4001) await tokenniYangila();
      qaytaUlanish(ulan);              // orqaga chekinish (backoff) bilan
    },
  );
}
```

---

## 10. Tekshiruv ro'yxati

- [ ] Tokenlar `flutter_secure_storage`da; refresh bir vaqtda bittadan; yangi refresh darhol saqlanadi
- [ ] Vaqt `toLocal()` bilan, sana o'girilmaydi, pul `Decimal`
- [ ] 401 → yangilash → bo'lmasa login; 403/400/409/423 → `detail`; 429 → `Retry-After`; 503 → keyinroq
- [ ] Har bir offline-yozuvda `uuid`; offline mijozga sotuv — `mijoz_uuid`
- [ ] Navbat: `ok` → o'chirish, `rad_etildi` → foydalanuvchiga ko'rsatish, `xato` → qayta urinish
- [ ] `keyingi_kursor` ma'lumot bilan bitta tranzaksiyada saqlanadi; upsert; `ochirilgan` va `ochirilganlar`
- [ ] Boshqa foydalanuvchi kirsa — lokal baza va kursor tozalanadi
- [ ] WebSocket: ping, 4001 → token yangilash, backoff bilan qayta ulanish
- [ ] Rasmlar token bilan, ro'yxatda kichik nusxa
- [ ] PIN faqat qurilmada (hash), 5 xato → chiqish va parol bilan qayta kirish
- [ ] Profil ekranida telefon faqat o'qish uchun (o'zgartirish — bos orqali)
