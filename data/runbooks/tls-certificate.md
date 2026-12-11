# Runbook: TLS Sertifika Süresinin Dolması

## Belirtiler
- Loglarda "certificate expires in N days" uyarısı görülür.
- Sertifika süresi dolduğunda istemciler "certificate has expired" hatası alır ve servis erişilemez olur.

## Müdahale
- Süre dolmadan önce sertifika yenileme için güvenlik/kimlik takımına ticket aç (create_ticket).
- Süreye 7 günden az kaldıysa ticket önceliği HIGH olmalıdır.
- Servisi yeniden başlatmak bu sorunu çözmez; yeniden başlatma önerilmez.

## Doğrulama
- Yeni sertifikanın bitiş tarihi kontrol edilir ve uyarı logları kaybolur.
