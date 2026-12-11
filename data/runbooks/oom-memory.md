# Runbook: Bellek Taşması (OutOfMemory / OOMKilled)

## Belirtiler
- Loglarda "java.lang.OutOfMemoryError", "OOMKilled" veya "CrashLoopBackOff" görülür.
- Bellek kullanımı %95 üstüne çıkar, ardından servis tamamen DOWN olur ve istek sayısı sıfıra düşer.
- GC pause sürelerinde belirgin artış olur.

## Olası Kök Nedenler
- Sınırsız büyüyen önbellek (cache) veya bellek sızıntısı.
- Container bellek limitinin (ör. 512Mi) iş yüküne göre düşük olması.

## Müdahale
- Servis DOWN ise ilk adım servisi yeniden başlatmaktır (restart_service). İnsan onayı gerekir.
- Tekrar eden OOM durumunda bellek limitinin artırılması ve heap dump analizi için sahibi takıma ticket aç (create_ticket).
- Kritik olmayan servislerde müdahale önceliği kritik servislerden sonra gelir.

## Doğrulama
- Yeniden başlatma sonrası bellek kullanımının %80 altında kalması ve restartCount artışının durması beklenir.
