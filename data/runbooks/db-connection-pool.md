# Runbook: Veritabanı Bağlantı Havuzu Tükenmesi

## Belirtiler
- Uygulama loglarında "Connection is not available", "pool exhausted" veya "DB_TIMEOUT" hataları görülür.
- Servisin p95 gecikmesi normalin 5 katından fazla artar, hata oranı yükselir.
- Veritabanı tarafında "too many clients already" veya "remaining connection slots are reserved" uyarıları çıkar.

## Olası Kök Nedenler
- Uzun süren sorgular (ör. index eksikliği nedeniyle yavaş SELECT) bağlantıları uzun süre tutar.
- Bağlantı sızıntısı (connection leak): bir iş parçacığı bağlantıyı geri bırakmaz. Loglarda "connection leak detected" uyarısı aranmalıdır.
- Trafik artışına göre havuz boyutunun (maximumPoolSize) küçük kalması.

## Teşhis Adımları
1. Servisin loglarında havuz kullanımını (active=X/Y) ve leak uyarılarını kontrol et.
2. postgres-main loglarında yavaş sorgu ve bağlantı sayısı uyarılarına bak.
3. Metriklerde hatanın başladığı zamanı ve son deployment zamanını karşılaştır.

## Müdahale
- Kısa vadeli: Etkilenen servisi kontrollü olarak yeniden başlat (restart_service). Bu, sızan bağlantıları serbest bırakır. İnsan onayı gerekir.
- Yük yüksekse servisi ölçeklendir (scale_service) ama veritabanı max_connections sınırını aşmamaya dikkat et.
- Kalıcı çözüm için yavaş sorguya index eklenmesi ve leak yapan iş parçacığının düzeltilmesi amacıyla sahibi takıma ticket aç (create_ticket).

## Doğrulama
- Yeniden başlatma sonrası 10 dakika boyunca hata oranının %1 altına inmesi beklenir.
