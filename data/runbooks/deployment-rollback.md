# Runbook: Hatalı Deployment Sonrası Geri Alma (Rollback)

## Belirtiler
- Hata oranı yeni bir deployment'tan hemen sonra (genellikle 0-15 dakika içinde) yükselir.
- Loglarda yeni sürümle gelen kod yolunda NullPointerException, ClassCastException gibi istisnalar görülür.
- Önceki sürümde bu hatalar yoktur.

## Teşhis Adımları
1. get_recent_deployments ile son deployment sürümünü ve zamanını öğren.
2. Hata başlangıç zamanını metriklerden bul ve deployment zamanıyla karşılaştır.
3. Hata mesajlarında yeni özellik veya feature flag izi ara.

## Müdahale
- Hata deployment ile ilişkiliyse önceki kararlı sürüme geri dön (rollback_deployment). İnsan onayı gerekir.
- Feature flag ile açılmış bir özellik varsa flag'i kapatmak da bir alternatiftir.
- Rollback sonrası geliştirici takımına hata detaylarıyla ticket aç (create_ticket).

## Doğrulama
- Rollback sonrası hata oranının deployment öncesi seviyeye dönmesi beklenir.
