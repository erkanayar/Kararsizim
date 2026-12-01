# Kararsızım

Kararsız kaldığın konularda herkese danışmak için hızlıca anket aç. Django + (Supabase) PostgreSQL, saf HTML/CSS/JS.

Canlı: <https://kararsizim-app-seven.vercel.app> (`main` dalına her push'ta Vercel otomatik deploy eder).

Proje planı: [`docs/KARARSIZIM_PLAN.md`](docs/KARARSIZIM_PLAN.md)

## Lokal kurulum (Windows / PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env        # DATABASE_URL tanımsızsa SQLite kullanılır
python manage.py migrate
python manage.py createsuperuser   # opsiyonel, /admin/ için
python manage.py runserver
```

Uygulama: <http://127.0.0.1:8000/>

Elle denemek için demo hesaplar ve anketler (yalnızca yerel SQLite'ta çalışır, gerçek veritabanına yazmaz; hesap bilgileri komutun dosyasında):

```powershell
$env:DATABASE_URL=""
python manage.py seed_demo
```

`.env` içinde `DATABASE_URL` tanımlı değilse yerelde `db.sqlite3` kullanılır.
Yerel geliştirme için `.env` dosyasında `DJANGO_DEBUG=True` olmalı.

## Testler

```powershell
python manage.py test                       # tümü, ~4-6 dk (testler her zaman SQLite kullanır)
python manage.py test polls.tests.ClosedTabTests   # yalnızca bir test sınıfı
```

## Ortam değişkenleri

| Değişken | Açıklama |
|---|---|
| `DJANGO_SECRET_KEY` | Gizli anahtar (`DEBUG=False` iken zorunlu) |
| `DJANGO_DEBUG` | `True` / `False` |
| `DATABASE_URL` | Supabase transaction pooler adresi (port 6543); boşsa SQLite |
| `ALLOWED_HOSTS` | Virgülle ayrılmış |
| `CSRF_TRUSTED_ORIGINS` | Virgülle ayrılmış |
| `EMAIL_HOST` | Şifre sıfırlama e-postaları için SMTP sunucusu (ör. `smtp.gmail.com`). Boşsa e-postalar terminale yazılır ve `DEBUG` kapalıyken şifre sıfırlama kapalı kalır |
| `EMAIL_PORT` | Varsayılan `587` (TLS) |
| `EMAIL_HOST_USER` | Gönderen hesap (Gmail adresi) |
| `EMAIL_HOST_PASSWORD` | Gmail **uygulama şifresi** (16 harf, boşluksuz); hesap parolası değil |
| `DEFAULT_FROM_EMAIL` | Görünen gönderen, ör. `Kararsızım <adres@gmail.com>` |

## Deployment (Supabase + Vercel)

Supabase yalnızca yönetilen PostgreSQL olarak kullanılır (Supabase Auth yok). Migration'lar Vercel'de değil, lokalden çalıştırılır.

1. **Supabase:** Proje oluştur, *Connect* bölümünden **transaction pooler** adresini (port `6543`) al.
2. **Migration (lokalden):** Adresi yalnızca yerel `.env` dosyana `DATABASE_URL=...` olarak yaz, sonra:

   ```powershell
   python manage.py migrate
   python manage.py createsuperuser
   ```

   Ardından `.env` içindeki `DATABASE_URL` satırını silersen ya da yorumlarsan yerel geliştirme SQLite'a döner.
3. **Vercel:** GitHub reposunu içe aktar. Framework otomatik Django olarak algılanır (`pyproject.toml` içindeki `[tool.vercel] entrypoint` yedek olarak durur). Python sürümü `.python-version` ile 3.13'e sabitlenir.
4. **Vercel ortam değişkenleri** (Project Settings → Environment Variables):

   | Değişken | Değer |
   |---|---|
   | `DJANGO_SECRET_KEY` | Yeni, uzun, rastgele bir değer |

   Vercel formunda Value kutusuna **yalnızca değeri** yaz (`AD=` öneki veya tırnak olmadan); yoksa derleme `UnknownSchemeError` gibi hatalarla durur.

   | `DJANGO_DEBUG` | `False` |
   | `DATABASE_URL` | Supabase transaction pooler adresi |
   | `ALLOWED_HOSTS` | `.vercel.app` ve varsa kendi alan adın |
   | `CSRF_TRUSTED_ORIGINS` | `https://*.vercel.app` ve varsa `https://alanadin.com` |

   Rastgele anahtar üretmek için:

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(50))"
   ```
5. Deploy sonrası kayıt → anket → oy akışını canlıda dene. Statik dosyaları Vercel derlemede `collectstatic` ile toplayıp CDN'den sunar (`STATIC_ROOT` tanımlı olduğu için).
6. **Model değişikliği olan push'lardan önce** `python manage.py migrate` komutunu `.env`'deki Supabase adresiyle lokalden çalıştır; Vercel migration çalıştırmaz.

### Supabase: RLS notu

Supabase, `public` şemasındaki tabloları RLS kapalıysa anon anahtarıyla REST API'den açar. Bu projedeki tüm tablolarda RLS **açık ve policy yok** (anon/authenticated erişimi tamamen kapalı); Django `postgres` rolüyle bağlandığı için etkilenmez. **Yeni bir migration yeni tablo eklediğinde** o tabloda da RLS'yi aç:

```sql
ALTER TABLE "public"."<tablo_adi>" ENABLE ROW LEVEL SECURITY;
```

Kontrol için Supabase panelindeki Security Advisor'ı kullan.
