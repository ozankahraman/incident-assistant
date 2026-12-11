# Politika: Olay Önem Seviyeleri ve Eskalasyon

## Önem Seviyeleri (Severity)
- SEV1: Kritik bir servis DOWN durumda veya kritik bir serviste hata oranı %20 ve üzeri. Ödeme gibi gelir etkileyen akışlar tamamen durmuş.
- SEV2: Kritik bir servis DEGRADED ve hata oranı %5 ile %20 arasında, ya da kritik olmayan bir servis DOWN.
- SEV3: Kullanıcıya etkisi sınırlı uyarılar (ör. yaklaşan sertifika süresi, düşük hata oranı).

## Eskalasyon
- SEV1: 15 dakika içinde nöbetçi yönetici bilgilendirilir, olay kanalı açılır.
- SEV2: Sahibi takım 30 dakika içinde bilgilendirilir.
- SEV3: Normal iş akışında ticket ile takip edilir.

## Aksiyon Kuralları
- Üretim ortamını değiştiren her aksiyon (restart, rollback, scale) insan onayı gerektirir.
- Asistan bir aksiyonu önerebilir ancak onay olmadan uygulanmış gibi raporlayamaz.
- Her olay için bir olay raporu (incident report) yazılır: özet, zaman çizelgesi, kök neden, alınan aksiyonlar.
