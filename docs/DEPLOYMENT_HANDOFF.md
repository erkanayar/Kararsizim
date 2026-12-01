# Deployment notu (Faz 2)

> Bu belge, uygulamayı canlıya alacak yeni bir oturum için yazıldı. Önce [CLAUDE.md](../CLAUDE.md) ve [KARARSIZIM_PLAN.md](KARARSIZIM_PLAN.md) okunmalı.
> **Hiçbir sır (parola, `DATABASE_URL`, `DJANGO_SECRET_KEY`) bu belgeye, commit'e veya sohbete yazılmaz.** Sırları kullanıcı kendisi Vercel formuna girer.

Son güncelleme: 2026-12-02 · GitHub `erkanayar/Kararsizim`, dal `main`.

## Uygulamanın durumu

| Faz | Durum |
|---|---|
| Faz 1 (yerel prototip) | Bitti |
| Faz 3 (arama, kullanıcı sayfası, paylaşım, sekmeler, bitiş süresi, karanlık mod) | Bitti |
| Ek özellikler | Ziyaretçi oyu (çerezle), anketi erken kapatma, Türkçe hata sayfaları, referans görsele göre yeni arayüz |
| Faz 2 (Supabase + Vercel) | **Canlıda** (2026-11-30): https://kararsizim-app-seven.vercel.app |
| Faz 4 (güvenlik ve hesap) | **Devam ediyor.** Yapıldı: e-postayla şifre sıfırlama (5 dk geçerli link, canlıda Gmail ile çalışıyor), parola değişince bildirim maili, giriş kilidi (IP başına 5 hata → 5 dk), ayarlar sayfası (kullanıcı adı / parola), avatar menüsü, 150 karakterlik profil yazısı, kapanan anketlerin yalnızca "Kapananlar" sekmesinde görünmesi. Kalan: aşağıdaki "Sonra" bölümü |

167 test geçiyor (`manage.py test`, her zaman SQLite kullanır, ~4-6 dk).

## Kurulum adımları ve durumu

### 1. Migration'lar (bitti)
2026-11-29'da yeni Supabase projesi `kararsizim` açıldı; `.env` artık ona bağlanıyor. Tüm migration'lar (`polls.0003_guest_votes` dahil) uygulandı ve `public` şemasındaki 13 tablonun hepsinde RLS açık, policy yok (Security Advisor yalnızca bilgi düzeyinde "RLS Enabled No Policy" diyor; beklenen durum). Yeni bir migration tablo eklerse o tabloda da `ENABLE ROW LEVEL SECURITY` gerekir; sonra `list_tables` ve `get_advisors(security)` ile doğrula.

2026-12-01: `accounts.0002_login_attempt` (giriş kilidi tablosu `accounts_loginattempt`) uygulandı; migration RLS'yi kendisi açar (yalnızca PostgreSQL'de). Artık 14 tablo, hepsinde RLS açık. Yeni tablo ekleyen migration'lar **kod `main`'e gitmeden önce** uygulanmalı; yoksa canlıda o tabloyu kullanan sayfalar 500 verir.

### 2. Superuser
Parola girmeyi gerektirdiği için **kullanıcı** çalıştırır: `.venv\Scripts\python manage.py createsuperuser`

### 3. Vercel projesi (bitti, kullanıcı panelden kurdu)
- **Vercel MCP şu ana kadar çalışmadı:** hesabın ekibi (`erkan12`, `team_q5pHX59sBIqEdn0ma4yh2mo7`) için `authorize_team_access` onayına rağmen sürekli 403 döndü. 2026-11-30'da da aynı. Proje: `kararsizim-app` (`prj_Ev60GEOxui3pEop5RpQMsfRLJqEK`), production adresi `kararsizim-app-seven.vercel.app`, `main` dalını izler.
- Framework "Django" algılanmalı. Python 3.13 `.python-version` ile sabit.
- Production ortamında şu 9 değişken tanımlı (Secret tipi; değer Value kutusuna **yalnızca değer** olarak girilir, `AD=` öneki veya tırnak olmadan). Değerler yerelde gitignore'daki `.env.vercel` dosyasında:

| Ad | Değer |
|---|---|
| `DJANGO_SECRET_KEY` | yeni, uzun, rastgele (`secrets.token_urlsafe(50)`) |
| `DJANGO_DEBUG` | `False` |
| `DATABASE_URL` | Supabase **transaction pooler** adresi, port **6543** (`aws-0-ap-northeast-1.pooler.supabase.com`), kullanıcı `postgres.<proje_ref>` |
| `ALLOWED_HOSTS` | `.vercel.app` |
| `CSRF_TRUSTED_ORIGINS` | `https://*.vercel.app` |
| `EMAIL_HOST` | `smtp.gmail.com` (2026-12-01'de eklendi) |
| `EMAIL_HOST_USER` | kullanıcının Gmail adresi |
| `EMAIL_HOST_PASSWORD` | o hesabın Gmail **uygulama şifresi** (yalnızca kullanıcıda) |
| `DEFAULT_FROM_EMAIL` | `Kararsızım <aynı Gmail adresi>` |

Supabase projesi: `kararsizim`, referans `cvtopppemavsjqdonath` (bölge `ap-northeast-1`). Vercel'e girilecek `DATABASE_URL`, `.env`'deki değerin aynısıdır. Parola yalnızca kullanıcıda. Eski proje `lascxpcfjwxirgxksjnm` artık kullanılmıyor.

### 4. Statik dosyalar (çözüldü)
`STATIC_ROOT` tanımlı olduğu için Vercel derlemede `collectstatic`'i kendisi çalıştırıp `/static/` dosyalarını CDN'den sunuyor (Vercel Django belgesi). WhiteNoise veya ek ayar gerekmedi.

### Performans notu
Fonksiyon varsayılan bölgede (ABD, `iad1`) çalışıyordu, veritabanı Tokyo'da: ana sayfa ~1,65 sn (veritabanı kullanmayan `/giris/` ~0,3 sn), oy verme 7 veritabanı işlemi yapıyor. 2026-12-02'de repoya `vercel.json` (`"regions": ["hnd1"]`, Hobby tek bölgeye izin verir) eklendi. **Deploy sonrası doğrula:** `curl -sI https://kararsizim-app-seven.vercel.app/ | grep -i x-vercel-id` çıktısındaki ikinci bölge `hnd1` olmalı (`kenar::fonksiyon::...`); ana sayfa ~0,5 sn civarına inmeli. Dashboard'da Settings → Functions → Region ayrı bir değer gösteriyorsa `vercel.json` onu geçersiz kılar. `config/tests.py` bozuk bir `vercel.json`'ı yakalar.

### 5. Geçmiş build hataları (tekrarlanmasın)
- `No module named 'django'`: Vercel, `pyproject.toml` varsa bağımlılıkları oradan kurar ve `requirements.txt`'i yok sayar. Artık `pyproject.toml` içinde dört bağımlılık listeli. **İki dosya senkron kalmalı.**
- `RuntimeError: DJANGO_SECRET_KEY must be set`: ortam değişkenleri deploy'dan önce girilmemişti.
- `[DJANGO_SETTINGS_FAILED] Failed to read Django application settings from /vercel/path0/manage.py` (2026-11-30): Vercel derlemede ayarları okurken anahtar yoksa `settings.py` hata veriyordu. Artık anahtar yoksa ayarlar yine yükleniyor, `SECRET_KEY` boş kalıyor ve Django ilk kullanımda `ImproperlyConfigured` veriyor (sabit yedek anahtar yok). Ortam değişkenleri Vercel'de yine de girilmeli.
- `UnknownSchemeError: Scheme '://' is unknown` (2026-11-30): Vercel'deki `DATABASE_URL` değerinin başında `DATABASE_URL=` veya tırnak vardı. Değer yalnızca `postgresql://...` olmalı.
- `kararsizim.vercel.app` ve `kararsizim-app.vercel.app` adresleri **başkasına ait**; senin projenin adresi değil. Önizleme adresleri Vercel girişiyle korunur; herkese açık test için production adresini (Overview → Domains) kullan.

## Canlıda doğrulama listesi
2026-11-30 kontrol edildi (veri yazmadan): sayfalar ve sekmeler 200, `/anket/yeni/` girişe yönlendiriyor, CSS/JS 200, 404 ve CSRF 403 sayfaları Türkçe, `DEBUG` kapalı, `csrftoken` çerezi `Secure`, HSTS/X-Frame-Options/nosniff başlıkları var, sayfalarda e-posta yok. Kötü `Host` isteği Vercel'de Django'ya ulaşmadan 404 dönüyor. Kayıt/anket/oy akışı ve `/admin/` girişi kullanıcı tarafından denenecek.

- Ana sayfa 200 ve CSS/JS dosyaları 200 (`/static/css/main.css`)
- Kayıt → giriş → anket oluştur → ziyaretçi olarak oy ver (çerez `Secure`+`HttpOnly`) → sonuçlar
- Sayfa kaynağında ve JSON'da e-posta/sır sızıntısı yok
- Hata sayfaları Türkçe (olmayan adres = 404; kötü `Host` = 400)
- `/admin/` girişi (superuser)
- Çerezler `Secure`, `DEBUG=False`

## Yerelde dikkat
- `.env` gerçek `DATABASE_URL` içerir ve `DJANGO_DEBUG=False`. `runserver`, `migrate`, `shell` gibi komutlar **gerçek Supabase'e** bağlanır. Yerel denemeler için `$env:DATABASE_URL=""` kullan (`.claude/launch.json` önizlemesi bunu zaten yapar). Demo veri: `$env:DATABASE_URL=""; python manage.py seed_demo` (yalnızca SQLite'ta çalışır; hesap bilgileri komutun dosyasında).
- Supabase'e demo/test verisi yazma. 
- Parolayı veya `DATABASE_URL`'i asla yazdırma (gerekirse `sed -E 's#(://[^:]+:)[^@]*@#\1***@#'` ile maskele).

## Sonra
Faz 4'te yapılanlar yukarıdaki tabloda. Şifre sıfırlama canlıda Gmail SMTP ile çalışıyor (kullanıcı 2026-12-01'de uçtan uca denedi). Henüz doğrulanmadı: giriş kilidinin canlıda gerçek IP'yi gördüğü: bir hatalı girişten sonra admin'de "Login attempts" satırının anahtarı kendi genel IP'n olmalı (10.x/127.x gibi bir iç adres değil). Canlı güncelleme eklendi (dakikada bir istek / açık sekme): birkaç gün sonra Vercel → Usage sayfasından istek ve süre kullanımına bak; limite yaklaşılırsa önce çok hafif bir "değişiklik var mı?" sorgusu eklenip tam sayfa yalnızca değişince çekilmeli. Ayrıca önerildi ama karar verilmedi: Vercel'de `ALLOWED_HOSTS`/`CSRF_TRUSTED_ORIGINS` değerlerini tam alan adına daraltmak, testlerde hızlı parola hash'i (tam paketi ~30-60 sn'ye indirir). Anket oluşturmada kullanıcı başına 5 dakikalık bekleme yapıldı. Kalanlar: oy verme ve kayıt için hız sınırı (ziyaretçi oyu çerez silinerek aşılabiliyor), şifre sıfırlama isteklerine sınır, e-posta doğrulama, içerik bildirme, sorgu optimizasyonu.
