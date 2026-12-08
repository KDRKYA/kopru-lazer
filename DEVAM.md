# Köprü Lazer: buradan devam

TikTok LIVE için lazer yazı oyunu. İzleyici hediye atınca adı, Boğaz köprüsünün fotoğrafında lazerle yazılmış gibi görünür.

## Çalıştırma (Windows)
1. Bilgisayarda Python 3.12 olsun. `ILK_KURULUM.bat` bir kere çalıştırılır, TikTok bağlantısı için `TIKTOK_KUR.bat` de çalıştırılır.
2. `KopruLazer.exe` açılır. Bu, sunucuyu (`server.py`, port 8765) ve oyun penceresini birlikte açar. Exe olmadan açmak için `BASLAT.bat` kullanılır.
3. Adresler:
   - Oyun ekranı: http://localhost:8765/ (OBS / LIVE Studio'ya pencere olarak eklenir)
   - Admin panel: http://localhost:8765/panel.html

## Dosyalar
- `index.html`: 1080×1920 oyun ekranı (canvas + WebGL). İçinde:
  - sahneler (`SCENES`), kalibrasyon (`cal`), mesh ayarı;
  - köprünün üst ve alt kenar sınırı (`deckClip` / `botClip`);
  - 3D deniz;
  - kayıt (WebCodecs, 60 fps);
  - siyah ekran koruması.
- `ocean3d.js`: Three.js ile canlı 3D deniz (Gerstner dalgaları).
- `panel.html`: admin paneli. İçinde:
  - yazı sırası;
  - TikTok istekleri;
  - mesh butonu;
  - "Su ve dalgalar" ayarları;
  - "Diğer ayarlar" bölümü.
- `server.py`: HTTP sunucu ve API. Görevleri:
  - ayarlar ve sahne sırası (`/api/store`, `/api/cmd`, `/api/live`);
  - kayıtları ffmpeg ile MP4'e çevirme;
  - `/api/olay` ile `olaylar.txt` günlüğü.
- `tiktok_bridge.py`: TikTokLive kütüphanesiyle yayına bağlanır. Hediye ve yorumları isteğe çevirir.
- `baslatici/`: `KopruLazer.exe` dosyasının kaynağı (.NET 9, WebView2). Çökünce kendini yeniden kurar. Derlemek için:
  `dotnet publish baslatici\KopruLazer.csproj -c Release -o <klasör>`
- `hediye_menusu/`: yayında gösterilen hediye menüsü PNG'si. İkonlar TikTok'un Tea, Little Crown ve Crown hediyeleri.

## Repoya girmeyenler (kişisel / büyük dosyalar)
`kisiler.json` (izleyiciler), `tiktok_ayar.json`, `kayitlar/`, `uploads/`, `yedek/`, günlük dosyaları. Bunlar ilk çalıştırmada boş başlar.

## Kurallar
- Bir dosyayı değiştirmeden önce `yedek/` klasörüne tarihli bir kopyasını al.
- Sunucuyu ya da oyun ekranını yeniden başlatmadan önce canlı yayın olmadığını kontrol et: `/api/live` → `connected: false`.

## Açık işler / notlar
- **TikTok ihlali (7.12.2026, 01:34–01:37):** "Bütünlük ve Özgünlük" kuralından kısa bir kısıtlama geldi. Hemen öncesinde izleyiciler "AI mı bu" diye yorum yazmıştı. Ekrana sürekli görünen bir "🎮 Dijital lazer oyunu · efekt" etiketi eklemek önerildi; bu oyunda henüz yok.
- **Oyun penceresi çökmesi:** Pencere yaklaşık her 1 saat 49 dakikada bir `RenderProcessExited` ile çöküyor. Kurtarma çalışıyor ama ekran anlık kararıyor. Sebep büyük ihtimalle zamanla şişen bellek, bakılmadı.
- **Galata Kulesi sürümü:** ayrı bir repoda, `KDRKYA/galata-kulesi` (port 8767).
