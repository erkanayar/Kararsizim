# Veri ihlali müdahale planı — Kararsızım

Kısa ve uygulanabilir bir kontrol listesi. Hukuki değerlendirme yerine geçmez; bildirim yükümlülüğü şüphesinde bir hukukçuya danış.

## Ne ihlal sayılır?
Kişisel verilerin (e-posta adresleri, kullanıcı adları, parola özetleri, oylar, yorumlar, IP kayıtları) yetkisiz kişilerce ele geçirilmesi ya da görülmesi. Örnekler: Supabase veritabanı parolasının veya `DATABASE_URL`'nin sızması, `DJANGO_SECRET_KEY`'in sızması, Gmail uygulama şifresinin sızması, Vercel hesabının ele geçirilmesi, başkasının verisini gösteren bir hata.

## 1. Tespit ve kayıt (hemen)
- Ne zaman, nasıl fark edildi, hangi sistem etkilendi? Bu dosyanın sonundaki **olay kaydına** yaz (tarih ve saatle).
- Kanıtları sakla: Vercel runtime logları (Dashboard → Project → Logs), Supabase logları (Dashboard → Logs).

## 2. Sınırlandırma (ilk saatler)
| Sızan / şüpheli | Yapılacak |
|---|---|
| `DATABASE_URL` / DB parolası | Supabase → Project Settings → Database → *Reset database password*; Vercel'de `DATABASE_URL`'yi güncelle, yeniden deploy et |
| `DJANGO_SECRET_KEY` | Yeni anahtar üret, Vercel'de değiştir, deploy et. **Tüm oturumlar düşer**, imzalı çerezler (`voter`, `voted_as`) ve açık doğrulama/sıfırlama linkleri geçersizleşir |
| Gmail uygulama şifresi | Google Hesabı → Güvenlik → Uygulama şifreleri → eskisini sil, yenisini Vercel'deki `EMAIL_HOST_PASSWORD`'e yaz |
| `CRON_SECRET` | Vercel'de yenile |
| Vercel / GitHub / Supabase hesabı | Parolayı değiştir, 2FA'yı aç ya da yenile, oturumları kapat, erişim tokenlarını iptal et |
| Uygulama hatası | Hatalı özelliği kapat (kodu geri al ve deploy et), sonra düzelt |
| Tek bir kullanıcının oturumu | Admin'de o kullanıcının parolasını değiştir (oturumları düşer) |

## 3. Etki analizi
- Hangi veri kategorileri, kaç kişi, hangi tarihten beri açıktı?
- Parolalar Django'nun PBKDF2 özetiyle saklanır; düz metin parola yoktur, ama zayıf parolalar kırılabilir. Kullanıcılara parola değişikliği öner.

## 4. Bildirim
- **KVKK md. 12/5:** Kişisel Verileri Koruma Kurulu'na, öğrenildiği andan itibaren **en geç 72 saat** içinde (Kurul kararı 2019/10), Kurum'un *Veri İhlali Bildirim Formu* ile. Gecikme olursa gerekçesini de yaz.
- **İlgili kişilere:** makul en kısa sürede, e-postayla (ne oldu, hangi veriler, ne yapmalılar, iletişim adresi). Gönderim Gmail kotasına takılabilir; gerekirse parti parti gönder.
- 7545 sayılı Siber Güvenlik Kanunu kapsamında bildirim gerekip gerekmediği belirsizdir; hukukçuya sor.

## 5. Giderme ve kök neden
- Sorunun kaynağını düzelt, testini yaz (`manage.py test`), deploy et.
- Aynı türden başka açık var mı, bak.

## 6. Belgeleme
Her olayı aşağıya ekle (bildirim yapılmasa bile).

## Olay kaydı
| Tarih | Ne oldu | Etkilenen veri / kişi sayısı | Alınan önlemler | Kurul / kişilere bildirim |
|---|---|---|---|---|
| — | — | — | — | — |
