# Deployment notu (Faz 2)

> Bu belge, uygulamayı canlıya alacak yeni bir oturum için yazıldı. Önce [CLAUDE.md](../CLAUDE.md) ve [KARARSIZIM_PLAN.md](KARARSIZIM_PLAN.md) okunmalı.
> **Hiçbir sır (parola, `DATABASE_URL`, `DJANGO_SECRET_KEY`) bu belgeye, commit'e veya sohbete yazılmaz.** Sırları kullanıcı kendisi Vercel formuna girer.

Son güncelleme: 2026-11-30 · Son commit: `fa16710` (GitHub `erkanayar/Kararsizim`, dal `main`).

## Uygulamanın durumu

| Faz | Durum |
|---|---|
| Faz 1 (yerel prototip) | Bitti |
| Faz 3 (arama, kullanıcı sayfası, paylaşım, sekmeler, bitiş süresi, karanlık mod) | Bitti |
| Ek özellikler | Ziyaretçi oyu (çerezle), anketi erken kapatma, Türkçe hata sayfaları, referans görsele göre yeni arayüz |
| Faz 2 (Supabase + Vercel) | **Canlıda** (2026-11-30): https://kararsizim-app-seven.vercel.app · kalan: superuser |
| Faz 4 (hız sınırı, şifre sıfırlama/e-posta doğrulama, içerik bildirme, sorgu optimizasyonu) | Başlanmadı |

116 test geçiyor (`manage.py test`, her zaman SQLite kullanır, ~3 dk).

## Kurulum adımları ve durumu

### 1. Migration'lar (bitti)
2026-11-29'da yeni Supabase projesi `kararsizim` açıldı; `.env` artık ona bağlanıyor. Tüm migration'lar (`polls.0003_guest_votes` dahil) uygulandı ve `public` şemasındaki 13 tablonun hepsinde RLS açık, policy yok (Security Advisor yalnızca bilgi düzeyinde "RLS Enabled No Policy" diyor; beklenen durum). Yeni bir migration tablo eklerse o tabloda da `ENABLE ROW LEVEL SECURITY` gerekir; sonra `list_tables` ve `get_advisors(security)` ile doğrula.

2026-12-01: `accounts.0002_login_attempt` (giriş kilidi tablosu `accounts_loginattempt`) uygulandı; migration RLS'yi kendisi açar (yalnızca PostgreSQL'de). Artık 14 tablo, hepsinde RLS açık. Yeni tablo ekleyen migration'lar **kod `main`'e gitmeden önce** uygulanmalı; yoksa canlıda o tabloyu kullanan sayfalar 500 verir.

### 2. Superuser
Parola girmeyi gerektirdiği için **kullanıcı** çalıştırır: `.venv\Scripts\python manage.py createsuperuser`

### 3. Vercel projesi (bitti, kullanıcı panelden kurdu)
- **Vercel MCP şu ana kadar çalışmadı:** hesabın ekibi (`erkan12`, `team_q5pHX59sBIqEdn0ma4yh2mo7`) için `authorize_team_access` onayına rağmen sürekli 403 döndü. 2026-11-30'da da aynı. Proje: `kararsizim-app` (`prj_Ev60GEOxui3pEop5RpQMsfRLJqEK`), production adresi `kararsizim-app-seven.vercel.app`, `main` dalını izler.
- Framework "Django" algılanmalı. Python 3.13 `.python-version` ile sabit.
- Production ortamında şu 5 değişken tanımlı (Secret tipi; değer Value kutusuna **yalnızca değer** olarak girilir, `AD=` öneki veya tırnak olmadan). Değerler yerelde gitignore'daki `.env.vercel` dosyasında:

| Ad | Değer |
|---|---|
| `DJANGO_SECRET_KEY` | yeni, uzun, rastgele (`secrets.token_urlsafe(50)`) |
| `DJANGO_DEBUG` | `False` |
| `DATABASE_URL` | Supabase **transaction pooler** adresi, port **6543** (`aws-0-ap-northeast-1.pooler.supabase.com`), kullanıcı `postgres.<proje_ref>` |
| `ALLOWED_HOSTS` | `.vercel.app` |
| `CSRF_TRUSTED_ORIGINS` | `https://*.vercel.app` |

Supabase projesi: `kararsizim`, referans `cvtopppemavsjqdonath` (bölge `ap-northeast-1`). Vercel'e girilecek `DATABASE_URL`, `.env`'deki değerin aynısıdır. Parola yalnızca kullanıcıda. Eski proje `lascxpcfjwxirgxksjnm` artık kullanılmıyor.

### 4. Statik dosyalar (çözüldü)
`STATIC_ROOT` tanımlı olduğu için Vercel derlemede `collectstatic`'i kendisi çalıştırıp `/static/` dosyalarını CDN'den sunuyor (Vercel Django belgesi). WhiteNoise veya ek ayar gerekmedi.

### Performans notu
Fonksiyon varsayılan bölgede (ABD), veritabanı Tokyo'da; ana sayfa ~1,5 sn. Vercel → Settings → Functions → Region `hnd1` (Tokyo) yapılırsa sorgular hızlanır (yapılmadı).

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
Faz 4: giriş kilidi (IP başına 5 hata → 5 dk) ve şifre sıfırlama (5 dk geçerli link) yazıldı. Şifre sıfırlama canlıda `EMAIL_HOST` ayarlanana kadar kapalı: önerilen sağlayıcı uygulamaya ayrılmış bir Gmail hesabı + uygulama şifresi (`.env.example`'daki `EMAIL_*` değişkenleri Vercel'e eklenir). Giriş kilidinin canlıda gerçek IP'yi gördüğünü doğrula: bir hatalı girişten sonra admin'de "Login attempts" satırının anahtarı kendi genel IP'n olmalı (10.x/127.x gibi bir iç adres değil). Kalanlar: oy verme ve kayıt için hız sınırı (ziyaretçi oyu çerez silinerek aşılabiliyor), şifre sıfırlama isteklerine sınır, e-posta doğrulama, içerik bildirme, sorgu optimizasyonu.
