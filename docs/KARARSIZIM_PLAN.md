# Kararsızım — Proje Planı ve Claude Code Talimatları

> Bu dosya projenin tek kaynak belgesidir. Claude Code'a vermeden önce repo köküne `CLAUDE.md` adıyla da koyabilirsin; böylece her oturumda otomatik okunur.
> Plan fazlara bölünmüştür. **Her seferinde yalnızca bir fazı uygula**, test et, commit'le, sonra bir sonrakine geç.

---

## 1. Proje Özeti

**Kararsızım**, kullanıcıların kararsız kaldıkları konularda diğer kullanıcılara danışmak için hızlıca anket açabildiği bir web uygulamasıdır.

Örnek: *"Bugün sinemaya mı gitsem, restorana mı?"* → 2–5 seçenekli bir anket → platformdaki herkes görür, üyeler oy verir.

### Temel kurallar
| Kural | Açıklama |
|---|---|
| Seçenek sayısı | Her ankette **en az 2, en fazla 5** seçenek |
| Görünürlük | Tüm anketler herkese açık, tek bir ortak akışta listelenir |
| Takip sistemi | **Yok.** Kullanıcı takip etme, arkadaş ekleme, kişisel akış yok |
| Üye olmayan ziyaretçi | Anketleri ve sonuçları **görüntüleyebilir**, anket oluşturamaz |
| Anket oluşturma | Yalnızca **giriş yapmış** kullanıcılar |
| Oy verme | **Giriş gerekmez**: ziyaretçiler de oy verir (imzalı çerezle tanınır), her ankete **tek oy** (bkz. 1.1) |
| Kimlik gösterimi | Anketlerde **kullanıcı adı** görünür, **e-posta asla** görünmez |

### 1.1 Prototip için alınan varsayılan kararlar
Bunlar prototipi basit tutmak için seçildi; istersen sonra değiştirilebilir:
- **Oy vermek için üyelik gerekmez** (*güncellendi: ilk planda üyelik gerekiyordu*). Ziyaretçiye ilk oyunda rastgele bir kimlik içeren imzalı bir çerez (`voter`, 1 yıl) verilir; tek oy kuralı bu kimlik için de veritabanı kısıtıyla zorunludur. Sınır: çerezleri silen biri tekrar oy verebilir (hız sınırı Faz 4'te). Giriş yapmış kullanıcı, aynı tarayıcıdan ziyaretçi olarak oy verdiği ankete tekrar oy veremez. Anket oluşturma ve silme hâlâ yalnızca üyelere açıktır.
- **Oy değiştirme yok.** Bir kullanıcı bir ankete bir kez oy verir.
- **Sonuçlar:** Oy vermiş kullanıcı ve ziyaretçiler yüzdeleri görür. Giriş yapmış ama henüz oy vermemiş kullanıcı önce seçenekleri görür, oy verince sonuçlar açılır (oylamayı etkilememek için).
- Kullanıcı kendi anketine oy verebilir.
- Anket sahibi kendi anketini silebilir. Düzenleme yok (oylar başladıktan sonra seçeneklerin değişmesi adaletsiz olur).

---

## 2. Teknoloji Yığını

| Katman | Teknoloji | Not |
|---|---|---|
| Backend | **Python 3.12 + Django 5.x** | Django'nun hazır auth sistemi kullanılacak |
| Veritabanı | **Supabase PostgreSQL** | Yalnızca Postgres veritabanı olarak; Supabase Auth / supabase-js **kullanılmayacak** |
| Frontend | **Django template + saf HTML, CSS, JavaScript** | Framework yok, build adımı yok, aynı repo |
| Deployment | **Vercel** (Python runtime) | Vercel, `manage.py`'yi algılayıp Django'yu sıfır yapılandırmayla çalıştırabiliyor |

### Python bağımlılıkları (minimum)
```
Django>=5.1,<6
dj-database-url
psycopg[binary]
python-dotenv
```
Başka paket ekleme; gerçekten gerekirse önce gerekçesini yaz.

### Neden Supabase Auth değil?
Kimlik doğrulamayı Django'nun kendi auth sistemiyle yapmak prototip için çok daha basit: tek bir kullanıcı tablosu, hazır parola hashleme, hazır oturum (session) ve CSRF koruması. Supabase burada yalnızca yönetilen bir PostgreSQL sunucusudur.

---

## 3. Mimari ve Klasör Yapısı

```
kararsizim/
├── manage.py
├── requirements.txt
├── pyproject.toml            # (opsiyonel) Vercel entrypoint ayarı için
├── .env.example
├── .gitignore
├── CLAUDE.md                 # bu dosya
├── config/                   # Django proje ayarları
│   ├── __init__.py
│   ├── settings.py
│   ├── urls.py
│   ├── wsgi.py
│   └── asgi.py
├── accounts/                 # kayıt, giriş, çıkış, özel kullanıcı modeli
│   ├── models.py
│   ├── forms.py
│   ├── views.py
│   ├── urls.py
│   └── admin.py
├── polls/                    # anketler, seçenekler, oylar
│   ├── models.py
│   ├── forms.py
│   ├── views.py
│   ├── urls.py
│   ├── admin.py
│   └── tests.py
├── templates/
│   ├── base.html
│   ├── accounts/
│   │   ├── register.html
│   │   └── login.html
│   └── polls/
│       ├── feed.html         # ana akış
│       ├── detail.html       # tek anket sayfası
│       ├── create.html       # anket oluşturma
│       └── _poll_card.html   # tekrar kullanılan kart parçası
└── static/
    ├── css/
    │   └── main.css
    └── js/
        ├── create-poll.js    # dinamik seçenek ekle/çıkar
        └── vote.js           # sayfa yenilemeden oy verme
```

---

## 4. Veri Modeli

### 4.1 `accounts.User` (özel kullanıcı modeli — **projenin en başında** oluşturulmalı)
`AbstractUser`'dan türetilir.

| Alan | Tip | Kural |
|---|---|---|
| `username` | CharField(30) | Benzersiz, 3–30 karakter, yalnızca harf, rakam, `_` ve `.`; büyük/küçük harf duyarsız benzersizlik |
| `email` | EmailField | **Benzersiz**, zorunlu, küçük harfe çevrilerek kaydedilir |
| `password` | (Django hash) | Django parola doğrulayıcıları açık (min. 8 karakter) |
| `date_joined` | DateTimeField | otomatik |
| `bio` | CharField(300) | *(Faz 4'te eklendi)* İsteğe bağlı, herkese açık profil yazısı; formlar en fazla **150** karakter kabul eder (sütun eski 300 sınırından kalan metinler kesilmesin diye 300) |

- `USERNAME_FIELD = "email"` → giriş **e-posta + parola** ile yapılır.
- `REQUIRED_FIELDS = ["username"]`
- `settings.AUTH_USER_MODEL = "accounts.User"`
- E-posta hiçbir şablonda, JSON yanıtında veya sayfa kaynağında **gösterilmez**.

### 4.2 `polls.Poll`
| Alan | Tip | Kural |
|---|---|---|
| `author` | FK → User | `on_delete=CASCADE`, `related_name="polls"` |
| `question` | CharField(200) | Zorunlu, min. 5 karakter |
| `description` | TextField | Opsiyonel, max 500 karakter |
| `created_at` | DateTimeField | `auto_now_add`, index'li |

`Meta.ordering = ["-created_at"]`

### 4.3 `polls.Choice`
| Alan | Tip | Kural |
|---|---|---|
| `poll` | FK → Poll | `CASCADE`, `related_name="choices"` |
| `text` | CharField(100) | Zorunlu |
| `order` | PositiveSmallIntegerField | 0–4, görüntüleme sırası |

- Bir ankette aynı metinli iki seçenek olamaz (büyük/küçük harf duyarsız, form seviyesinde kontrol).
- 2–5 sınırı **sunucu tarafında** (form/view) zorunlu tutulur; JS sadece kolaylık sağlar.

### 4.4 `polls.Vote`
| Alan | Tip | Kural |
|---|---|---|
| `user` | FK → User | `CASCADE` |
| `poll` | FK → Poll | `CASCADE`, `related_name="votes"` |
| `choice` | FK → Choice | `CASCADE`, `related_name="votes"` |
| `created_at` | DateTimeField | `auto_now_add` |

- `UniqueConstraint(fields=["user", "poll"], name="one_vote_per_user_per_poll")` → **tek oy kuralı veritabanı seviyesinde** garanti.
- Kayıt sırasında `choice.poll_id == poll_id` olduğu doğrulanır.
- Oy sayıları `annotate(Count("votes"))` ile hesaplanır; ayrı bir sayaç alanı tutulmaz (prototip için yeterli ve tutarlı).

---

## 5. Sayfalar ve URL'ler

| URL | View | Erişim | Açıklama |
|---|---|---|---|
| `/` | `feed` | Herkes | Tüm anketler, en yeniden eskiye, sayfa başına 10 (Django `Paginator`) |
| `/anket/<id>/` | `poll_detail` | Herkes | Tek anket, seçenekler/sonuçlar |
| `/anket/yeni/` | `poll_create` | Giriş gerekli | Anket oluşturma formu |
| `/anket/<id>/oy/` | `vote` | Herkes, POST | Oy verir; `fetch` ile çağrılırsa JSON, normal form ise redirect döner |
| `/anket/<id>/sil/` | `poll_delete` | Sadece sahibi, POST | Anketi siler |
| `/kayit/` | `register` | Sadece misafir | Kullanıcı adı + e-posta + parola + parola tekrar |
| `/giris/` | `login` | Sadece misafir | E-posta + parola |
| `/cikis/` | `logout` | Giriş gerekli, POST | Çıkış |
| `/ayarlar/` | `account_settings` | Giriş gerekli | *(Faz 4)* Kullanıcı adı ve parola değiştirme |
| `/profil-yazisi/` | `bio_update` | Giriş gerekli, POST | *(Faz 4)* Profil sayfasındaki yerinde düzenleme formunun kaydı |
| `/sifremi-unuttum/` | `password_reset` | Herkes | *(Faz 4)* E-posta ile sıfırlama linki ister; ardından `/sifremi-unuttum/gonderildi/`, `/sifre-sifirla/<uid>/<token>/`, `/sifre-sifirla/tamam/` |
| `/eposta-dogrula/<token>/` | `verify_email` | Herkes | *(Faz 4)* Kayıtta mailde gelen doğrulama linki |
| `/eposta-dogrula/tekrar/` | `resend_verification` | Giriş gerekli, POST | *(Faz 4)* Doğrulama linkini tekrar gönder |
| `/anket/<id>/yorum/` | `comment_create` | Giriş + doğrulanmış e-posta + oy (veya anket sahibi), POST | *(Faz 4)* Yorum yaz |
| `/yorum/<id>/sil/` | `comment_delete` | Yorumu yazan veya anket sahibi, POST | *(Faz 4)* Yorumu sil |
| `/anket/<id>/bildir/`, `/yorum/<id>/bildir/` | `report_poll`, `report_comment` | Giriş gerekli, POST | *(Faz 4)* Anketi / yorumu bildir |
| `/admin/` | Django admin | Superuser | Hızlı yönetim için |

- Giriş gerektiren sayfaya misafir girerse `/giris/?next=...` yönlendirmesi.
- Kayıttan sonra kullanıcı otomatik giriş yapar ve ana akışa döner.
- Tüm mesajlar (başarılı kayıt, oy alındı, hata vb.) Django `messages` framework'ü ile **Türkçe** gösterilir.

### `vote` endpoint JSON yanıtı
```json
{
  "ok": true,
  "total_votes": 42,
  "user_choice_id": 7,
  "choices": [
    {"id": 7, "text": "Sinema", "votes": 25, "percent": 59.5},
    {"id": 8, "text": "Restoran", "votes": 17, "percent": 40.5}
  ]
}
```
Hata durumları: zaten oy verilmiş → `409`, geçersiz seçenek → `400`, giriş yok → `401` (JSON) / redirect (form).

---

## 6. Arayüz ve Tasarım Rehberi

**Hedef kitle:** gençler. **Tarz:** açık zeminli, canlı renklerin üzerine yumuşak ton (tint) bindirilmiş, ferah, temiz ve eğlenceli bir arayüz. Sert siyahlar ve gri kurumsal görünüm yok.

### 6.1 Renk paleti (CSS değişkenleri)
```css
:root {
  /* zemin */
  --bg:            #FBF8FF;   /* lila tonlu çok açık zemin */
  --surface:       #FFFFFF;
  --surface-tint:  #F3EEFF;   /* kart hover / ikincil yüzey */

  /* ana renkler */
  --primary:       #7C5CFF;   /* canlı mor */
  --primary-soft:  #E9E3FF;
  --accent:        #FF5DA2;   /* şeker pembe */
  --accent-soft:   #FFE3EF;

  /* metin */
  --text:          #2A2340;   /* morumsu koyu, saf siyah değil */
  --text-muted:    #6E6788;

  /* durum */
  --success:       #22C59A;
  --danger:        #FF5C6C;

  /* 5 seçenek rengi — her seçenek kendi rengini alır */
  --opt-1: #7C5CFF;  --opt-1-soft: #ECE6FF;  /* mor */
  --opt-2: #FF5DA2;  --opt-2-soft: #FFE6F1;  /* pembe */
  --opt-3: #2EC4B6;  --opt-3-soft: #DDF7F4;  /* nane */
  --opt-4: #FFB830;  --opt-4-soft: #FFF2D6;  /* güneş sarısı */
  --opt-5: #FF7A50;  --opt-5-soft: #FFE8DF;  /* mercan */

  --radius-lg: 20px;
  --radius-md: 14px;
  --shadow: 0 8px 24px rgba(124, 92, 255, 0.10);
}
```
- Başlık bandı / hero alanında `--primary` → `--accent` arası yumuşak bir gradient kullanılabilir.
- Metin/zemin kontrastı en az **WCAG AA (4.5:1)** olmalı; renkli buton üzerindeki yazılar beyaz ve kalın.

### 6.2 Tipografi
- Font: **"Plus Jakarta Sans"** (Google Fonts), yedek: `system-ui, sans-serif`.
- Başlıklar 700–800 ağırlık, gövde 400–500. Gövde 16px, satır yüksekliği 1.6.

### 6.3 Bileşenler
- **Anket kartı:** beyaz, `--radius-lg`, `--shadow`; üstte yazar avatarı (kullanıcı adının ilk harfi, renkli daire) + `@kullaniciadi` + "3 saat önce"; ortada soru (büyük, kalın); altta seçenekler ve "42 oy" bilgisi.
- **Seçenek butonu (oy verilmemiş):** her seçenek kendi `--opt-N-soft` zemininde, `--opt-N` kenarlıklı hap şekli; hover'da hafif büyüme.
- **Sonuç çubuğu (oy verilmiş):** seçenek genişliğinde arka plan barı `--opt-N`, yüzdeye göre soldan dolan animasyon (CSS `transition: width .6s ease`); kullanıcının seçtiği seçenekte ✓ işareti.
- **Butonlar:** ana buton `--primary` dolgulu, hap şekli; ikincil buton `--primary-soft`.
- **Boş durum:** "Henüz anket yok. İlk kararsızlığını sen paylaş! 🤔" + oluştur butonu.
- **Üst menü:** solda logo ("kararsızım" + 🤔 ya da ⚖️), sağda misafire "Giriş / Kayıt ol", üyeye "+ Anket oluştur", `@kullaniciadi`, "Çıkış".

### 6.4 Genel kurallar
- **Mobil öncelikli** (önce 375px, sonra masaüstü max-width ~680px ortalanmış akış).
- Tüm metinler **Türkçe**; `LANGUAGE_CODE = "tr"`, `TIME_ZONE = "Europe/Istanbul"`. Zamanlar "3 saat önce" biçiminde (`naturaltime` için `django.contrib.humanize`).
- Erişilebilirlik: form etiketleri `<label>`, butonlar gerçek `<button>`, görünür focus halkası.
- Saf CSS; Bootstrap/Tailwind gibi CSS framework'ü **yok**.

---

## 7. Ortam Değişkenleri ve Ayarlar

`.env.example`:
```
DJANGO_SECRET_KEY=degistir-beni
DJANGO_DEBUG=True
DATABASE_URL=postgresql://postgres.<PROJE_REF>:<PAROLA>@aws-0-<BOLGE>.pooler.supabase.com:6543/postgres
ALLOWED_HOSTS=localhost,127.0.0.1,.vercel.app
CSRF_TRUSTED_ORIGINS=https://*.vercel.app
```

`settings.py` önemli noktalar:
- `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` ortam değişkeninden okunur; `.env` yalnızca lokalde `python-dotenv` ile yüklenir.
- Veritabanı:
  ```python
  DATABASES = {"default": dj_database_url.config(conn_max_age=0, ssl_require=not DEBUG)}
  DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True
  ```
  Vercel serverless olduğu için Supabase'in **transaction pooler** bağlantısı (port **6543**) kullanılır. Bu modda server-side cursor'lar çalışmadığından kapatılır.
- `DATABASE_URL` tanımlı değilse lokalde SQLite'a düşebilir (sadece geliştirme kolaylığı için).
- `STATIC_URL = "/static/"`, `STATICFILES_DIRS = [BASE_DIR / "static"]`, `STATIC_ROOT = BASE_DIR / "staticfiles"`.
- Prod'da: `SESSION_COOKIE_SECURE = True`, `CSRF_COOKIE_SECURE = True`, `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")`.

---

## 8. Fazlar

### FAZ 1 — Çalışan Prototip (lokal) ✅ *şimdi yapılacak*

**Kapsam**
1. Django projesi (`config`), `accounts` ve `polls` uygulamaları, Bölüm 3'teki klasör yapısı.
2. Özel `User` modeli (Bölüm 4.1) — **ilk migration'dan önce**.
3. `Poll`, `Choice`, `Vote` modelleri, kısıtlar ve admin kayıtları.
4. Kayıt / giriş / çıkış (Bölüm 5).
5. Ana akış (sayfalamalı), anket detay, anket oluşturma, anket silme.
6. Oy verme: hem normal form POST hem `vote.js` ile `fetch` (CSRF token'ı cookie'den okunur), sonuç çubukları animasyonlu açılır.
7. `create-poll.js`: "+ Seçenek ekle" (max 5'te buton gizlenir), her seçenekte "×" kaldır (min 2'de gizlenir). JS kapalıyken de 2 boş seçenekli form çalışır.
8. Bölüm 6'daki tasarım sistemiyle `main.css`.
9. Temel testler (`polls/tests.py`, `accounts` testleri):
   - Misafir akışı ve detayı görebilir, oluşturma sayfası `/giris/`'e yönlendirir.
   - 1 veya 6 seçenekli anket reddedilir; 2 ve 5 kabul edilir.
   - Aynı kullanıcı ikinci kez oy veremez (409).
   - Başka anketin seçeneğiyle oy verilemez.
   - Sayfa HTML'inde başka kullanıcıların e-postası geçmez.
   - Aynı e-posta veya kullanıcı adıyla ikinci kayıt reddedilir.
10. `README.md`: lokal kurulum adımları.

**Kapsam dışı:** deployment, arama, kategoriler, profil sayfası, şifre sıfırlama, e-posta doğrulama.

**Bitti sayılma kriterleri**
- `python manage.py test` tamamen geçiyor.
- `python manage.py runserver` ile: kayıt ol → anket oluştur → çıkış → ikinci hesapla oy ver → sonuçları gör akışı sorunsuz.
- Mobil genişlikte (375px) düzen bozulmuyor.

**Claude Code'a verilecek prompt:**
> `CLAUDE.md` dosyasını baştan sona oku. Sadece **FAZ 1**'i uygula. Önce kısa bir uygulama planı çıkar ve bana göster, onaylarsam başla. Lokalde `DATABASE_URL` yoksa SQLite kullan. Bölüm 4'teki model kurallarına ve Bölüm 6'daki tasarım rehberine birebir uy. Ek paket ekleme. Bitince testleri çalıştır, sonuçları ve lokal çalıştırma adımlarını özetle.

---

### FAZ 2 — Supabase + Vercel Deployment *(Faz 1 bitince)*

**Kapsam (özet)**
- Supabase'de proje oluşturma, **transaction pooler** bağlantı adresinin `DATABASE_URL` olarak alınması.
- Migration'ların lokalden Supabase'e karşı çalıştırılması (`python manage.py migrate`) ve superuser oluşturulması. Vercel üzerinde migration çalıştırılmaz.
- Vercel projesi: GitHub reposunu bağlama, ortam değişkenlerini (Bölüm 7) Vercel'e ekleme, prod ayarları (`DEBUG=False`).
- Vercel'in Django algılamasının çalıştığını doğrulama; algılamazsa entrypoint'i `pyproject.toml` içinde `config.wsgi:application` olarak belirtme. Statik dosyaların CDN'den geldiğini kontrol etme.
- Canlıda uçtan uca test.

> Detaylı Faz 2 promptunu Faz 1 bittiğinde hazırlayacağız (o an Vercel ve Supabase panellerindeki güncel adımlara bakarak).

---

### FAZ 3 — Kullanıcı Deneyimi İyileştirmeleri *(fikir listesi)*
- Akışta sekmeler: **En yeni / En çok oylanan / Henüz oy vermediklerim**
- Anket arama (soru metninde)
- Basit kullanıcı sayfası: `/@kullaniciadi` → kullanıcının açtığı anketler (takip yok, sadece liste)
- Anket için opsiyonel bitiş süresi (ör. 1 saat / 1 gün / 1 hafta) ve "sonuçlandı" rozeti
- Paylaşım linki kopyalama butonu, Open Graph meta etiketleri
- Karanlık mod

### FAZ 4 — Güvenlik ve Ölçek *(fikir listesi)*
- *(yapıldı)* Hız sınırları: kullanıcı başına 5 dakikada bir anket; aynı IP'den 10 dakikada en fazla 30 oy; aynı IP'den saatte en fazla 3 kayıt; kişi başı dakikada en fazla 3 yorum; saatte en fazla 3 doğrulama maili
- *(yapıldı)* Şifre sıfırlama (e-postayla link, 5 dakika geçerli, canlıda Gmail SMTP ile çalışıyor; parola değişince bildirim maili gider)
- *(yapıldı)* E-posta doğrulama: kayıtta 3 gün geçerli bir link gönderilir. Doğrulanmamış hesap giriş yapıp oy verebilir ama anket açamaz ve yorum yazamaz; sayfanın üstünde "linki tekrar gönder" uyarısı görünür. Bu özellik gelmeden önce açılmış hesaplar doğrulanmış sayıldı.
- *(yapıldı)* Yorumlar: anket sayfasının altında düz liste (en fazla 300 karakter, düz metin, düzenleme yok). Oy vermemiş biri sonucu öğrenmesin diye yorumlar oy verdikten (ya da anket kapandıktan) sonra görünür; yazmak için giriş, doğrulanmış e-posta ve oy gerekir (anketin sahibi oy vermeden de yazabilir). Yorumu yazan da anketin sahibi de yorumu silebilir. Kartlarda yorum sayısı görünür.
- *(yapıldı)* Giriş kilidi: aynı IP'den 5 hatalı parola → 5 dakika giriş yok
- *(yapıldı)* Ayarlar sayfası: kullanıcı adı ve parola değiştirme (parola değişince bildirim maili), isteğe bağlı 150 karakterlik herkese açık profil yazısı (profil sayfasında yerinde düzenlenir, kayıtta da yazılabilir), sağ üstte avatar menüsü
- *(yapıldı)* Kapanan anketler yalnızca "Kapananlar" sekmesinde listelenir (detay ve profil sayfalarında görünmeye devam eder)
- *(yapıldı)* Canlı güncelleme: sayfa yenilenmeden yeni anketler ve yeni oylar görünür (dakikada bir kontrol, sekme görünürken ve son 5 dakikada etkileşim varken; ücretsiz sürüm limitleri için seyrek tutuldu)
- *(yapıldı)* Anketin sahibi kendi anketinin oy yüzdelerini oy vermeden de görür (oy butonları kalır, isterse oy verebilir); başka kimse oy vermeden yüzde göremez
- *(yapıldı)* Avatar seçimi: fotoğraf yükleme yok; kullanıcı kendi profil sayfasında avatarına tıklayıp 16 hazır avatardan birini ya da renkli baş harfini seçer: 8 insan (farklı ten renkleri ve saç tipleri, başörtülü, sakallı, bıyıklı, beyaz saçlı, kapüşonlu) ve 8 hayvan (kedi, köpek, tilki, baykuş, panda, tavşan, ayı, penguen); Ayarlar sayfası profile yönlendirir. Avatar menüde, profilde ve yorumlarda görünür. İleride sayı artırılabilir.
- *(yapıldı)* Uygunsuz içerik bildirme: giriş yapmış kullanıcı bir anketi veya yorumu sebep seçerek bir kez bildirebilir; hiçbir şey otomatik gizlenmez, bildirimler Django admin'de incelenir ve gerekirse içerik oradan silinir
- *(yapıldı)* Sorgu optimizasyonu: akış, profil ve anket sayfası içerik arttıkça sabit sayıda sorguyla çalışır (testle korunuyor). Sayaç önbelleği eklenmedi; bu ölçekte gerek yok

---

## 9. Claude Code İçin Genel Çalışma Kuralları
1. Her fazdan önce plan çıkar, onay al; fazın kapsamı dışına çıkma.
2. Kod yorumları ve değişken adları İngilizce, **kullanıcıya görünen tüm metinler Türkçe**.
3. İş kuralları (2–5 seçenek, tek oy, giriş zorunluluğu, e-posta gizliliği) her zaman **sunucu tarafında** doğrulanır; JS asla tek güvence değildir.
4. Sırları (`SECRET_KEY`, veritabanı parolası) asla koda veya commit'e yazma; `.env` `.gitignore`'da olmalı.
5. Her anlamlı adımdan sonra testleri çalıştır.
6. Basit tut: prototip aşamasındayız. Yeni bir kütüphane, katman veya soyutlama eklemeden önce gerekçesini yaz.
