# Runbook: API Gateway Yüksek Gecikme ve Upstream Hataları

## Belirtiler
- api-gateway p95 gecikmesi ve hata oranı yükselir.
- Gateway loglarında "Upstream timeout", "Upstream returned 500" veya "connection refused" mesajları görülür.

## Teşhis Adımları
1. Gateway nadiren kök nedendir. Önce loglarda hangi upstream servisin hata verdiğini bul.
2. Gateway'in bağımlılıklarını (dependencies) listele ve her birinin durumunu kontrol et.
3. Kök nedeni upstream serviste ara; o servisin runbook'unu uygula.

## Müdahale
- Gateway'i yeniden başlatmak genellikle işe yaramaz. Upstream servis düzeldiğinde gateway kendiliğinden toparlanır.
- Circuit breaker'ın OPEN/HALF_OPEN durumu, upstream servisin sorunlu olduğunu doğrular.
