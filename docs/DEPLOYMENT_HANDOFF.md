# Deployment devir notu (Faz 2'nin kalanı)

> Bu belge, uygulamayı canlıya alacak yeni bir oturum için yazıldı. Önce [CLAUDE.md](../CLAUDE.md) ve [KARARSIZIM_PLAN.md](KARARSIZIM_PLAN.md) okunmalı.
> **Hiçbir sır (parola, `DATABASE_URL`, `DJANGO_SECRET_KEY`) bu belgeye, commit'e veya sohbete yazılmaz.** Sırları kullanıcı kendisi Vercel formuna girer.

Son güncelleme: 2026-11-29 · Son commit: `22787a7` (GitHub `erkanayar/Kararsizim`, dal `main`).

## Uygulamanın durumu

| Faz | Durum |
|---|---|
| Faz 1 (yerel prototip) | Bitti |
| Faz 3 (arama, kullanıcı sayfası, paylaşım, sekmeler, bitiş süresi, karanlık mod) | Bitti |
| Ek özellikler | Ziyaretçi oyu (çerezle), anketi erken kapatma, Türkçe hata sayfaları, referans görsele göre yeni arayüz |
| Faz 2 (Supabase + Vercel) | **Yarım** → bu belge |
| Faz 4 (hız sınırı, şifre sıfırlama/e-posta doğrulama, içerik bildirme, sorgu optimizasyonu) | Başlanmadı |

116 test geçiyor (`manage.py test`, her zaman SQLite kullanır, ~3 dk).

## Deployment için kalanlar (sırayla)

### 1. Migration'ları Supabase'e uygula
Supabase'de `polls.0002_poll_ends_at` ve `polls.0003_guest_votes` **uygulanmadı** (ilk migration'lar uygulandı). Yeni tablo eklemiyorlar, RLS durumu değişmez.

- Bunun için `.env` içindeki `DATABASE_URL` kullanılır (yerelde zaten tanımlı, **boşaltılmamalı**):
  `.venv\Scripts\python manage.py migrate`
- Sonra Supabase MCP ile `list_tables` ve `get_advisors(security)` ile RLS'nin hâlâ açık olduğunu doğrula. Yeni bir tablo eklenirse o tabloda da `ENABLE ROW LEVEL SECURITY` gerekir.

### 2. Superuser
Parola girmeyi gerektirdiği için **kullanıcı** çalıştırır: `.venv\Scripts\python manage.py createsuperuser`

### 3. Vercel projesi (kullanıcı panelden kurar)
- **Vercel MCP şu ana kadar çalışmadı:** hesabın ekibi (`erkan12`, `team_q5pHX59sBIqEdn0ma4yh2mo7`) için `authorize_team_access` onayına rağmen sürekli 403 döndü. Proje oluşturmayı kullanıcıya bırak: vercel.com/new → `erkanayar/Kararsizim` → Import. (Önceki projeyi kullanıcı sildi, sıfırdan kurulacak.)
- Framework "Django" algılanmalı. Python 3.13 `.python-version` ile sabit.
- **Deploy'a basmadan önce** şu 5 ortam değişkeni girilmeli (ilk deploy'un hata vermesinin nedeni buydu):

| Ad | Değer |
|---|---|
| `DJANGO_SECRET_KEY` | yeni, uzun, rastgele (`get_random_secret_key()`) |
| `DJANGO_DEBUG` | `False` |
| `DATABASE_URL` | Supabase **transaction pooler** adresi, port **6543** (`aws-0-ap-northeast-1.pooler.supabase.com`), kullanıcı `postgres.<proje_ref>` |
| `ALLOWED_HOSTS` | `.vercel.app` |
| `CSRF_TRUSTED_ORIGINS` | `https://*.vercel.app` |

Supabase proje referansı: `lascxpcfjwxirgxksjnm` (bölge `ap-northeast-1`). Parola yalnızca kullanıcıda.

### 4. Bilinen sorun: statik dosyalar (çözülmedi)
`DEBUG=False` iken Django `/static/` dosyalarını kendisi sunmaz. Yerelde bunu `runserver --insecure` ile geçici çözdük (`.claude/launch.json`); **Vercel'de bu geçerli değil.** İlk deploy'dan sonra CSS/JS'in gelip gelmediğine bak. Gelmezse iki seçenek:
1. `collectstatic` çıktısını Vercel'in CDN'den sunduğu `public/` klasörüne yazmak (ek paket yok; `STATIC_ROOT` ve build komutu ayarı gerekir).
2. WhiteNoise eklemek: ek bağımlılık olduğu için önce gerekçesi yazılıp kullanıcıdan onay alınmalı. Eklenirse `requirements.txt` **ve** `pyproject.toml` birlikte güncellenmeli.

### 5. Geçmiş build hataları (tekrarlanmasın)
- `No module named 'django'`: Vercel, `pyproject.toml` varsa bağımlılıkları oradan kurar ve `requirements.txt`'i yok sayar. Artık `pyproject.toml` içinde dört bağımlılık listeli. **İki dosya senkron kalmalı.**
- `RuntimeError: DJANGO_SECRET_KEY must be set`: ortam değişkenleri deploy'dan önce girilmemişti.
- `kararsizim.vercel.app` adresi **başkasına ait**; senin projenin adresi değil. Önizleme adresleri Vercel girişiyle korunur; herkese açık test için production adresini (Overview → Domains) kullan.

## Canlıda doğrulama listesi
- Ana sayfa 200 ve CSS/JS dosyaları 200 (`/static/css/main.css`)
- Kayıt → giriş → anket oluştur → ziyaretçi olarak oy ver (çerez `Secure`+`HttpOnly`) → sonuçlar
- Sayfa kaynağında ve JSON'da e-posta/sır sızıntısı yok
- Hata sayfaları Türkçe (olmayan adres = 404; kötü `Host` = 400)
- `/admin/` girişi (superuser)
- Çerezler `Secure`, `DEBUG=False`

## Yerelde dikkat
- `.env` gerçek `DATABASE_URL` içerir ve `DJANGO_DEBUG=False`. `runserver`, `migrate`, `shell` gibi komutlar **gerçek Supabase'e** bağlanır. Yerel denemeler için `$env:DATABASE_URL=""` kullan (`.claude/launch.json` önizlemesi bunu zaten yapar). Demo veri: `$env:DATABASE_URL=""; python manage.py seed_demo` (yalnızca SQLite'ta çalışır; hesap bilgileri komutun dosyasında).
- Supabase'e demo/test verisi yazma. Şu an Supabase'de kullanıcı, anket ve oy tabloları boş.
- Parolayı veya `DATABASE_URL`'i asla yazdırma (gerekirse `sed -E 's#(://[^:]+:)[^@]*@#\1***@#'` ile maskele).

## Sonra
Faz 4: önerilen sıra hız sınırı (oy verme ve kayıt; ziyaretçi oyu çerez silinerek aşılabildiği için), sonra şifre sıfırlama/e-posta doğrulama (e-posta servisi kararı gerekir), içerik bildirme, sorgu optimizasyonu.
