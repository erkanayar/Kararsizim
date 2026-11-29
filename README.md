# Kararsızım

Kararsız kaldığın konularda herkese danışmak için hızlıca anket aç. Django + (Supabase) PostgreSQL, saf HTML/CSS/JS.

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

`.env` içinde `DATABASE_URL` tanımlı değilse yerelde `db.sqlite3` kullanılır.
Yerel geliştirme için `.env` dosyasında `DJANGO_DEBUG=True` olmalı.

## Testler

```powershell
python manage.py test
```

## Ortam değişkenleri

| Değişken | Açıklama |
|---|---|
| `DJANGO_SECRET_KEY` | Gizli anahtar (`DEBUG=False` iken zorunlu) |
| `DJANGO_DEBUG` | `True` / `False` |
| `DATABASE_URL` | Supabase transaction pooler adresi (port 6543); boşsa SQLite |
| `ALLOWED_HOSTS` | Virgülle ayrılmış |
| `CSRF_TRUSTED_ORIGINS` | Virgülle ayrılmış |
