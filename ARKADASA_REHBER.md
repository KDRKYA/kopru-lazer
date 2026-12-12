# Köprü Lazer: kendi videonu koyma ve ayarlama rehberi

Bu rehber, oyunu ilk kez açacak ve kendi köprü videosunu koyacak kişi için yazıldı. Adımları sırayla yap.

---

## 1. İndir ve kur (bir kere)

1. GitHub'da bu sayfada yeşil **Code** düğmesine bas, sonra **Download ZIP** de. ZIP'i masaüstüne çıkar.
2. Bilgisayarda **Python 3.12** kurulu olsun (python.org). Kurarken **"Add Python to PATH"** kutusunu işaretle.
3. Klasörde **`ILK_KURULUM.bat`** dosyasına çift tıkla, bitmesini bekle.
4. TikTok canlı yayına bağlanacaksan **`TIKTOK_KUR.bat`** dosyasını da bir kere çalıştır.
5. **`KopruLazer.exe`** ile oyunu aç. Oyun penceresi açılır.
6. Tarayıcıda admin paneli aç: **http://localhost:8765/panel.html**
   Tüm ayarlar buradan yapılır. Oyun penceresi ayrı durur, panelde ne değiştirirsen anında oyuna yansır.

> Klavye kısayolları (oyun penceresindeyken): **F** = tam ekran, **Boşluk** = sıradaki yazıya geç.

---

## 2. Kendi videonu koy

### Video nasıl olmalı?
- **Dikey (telefon gibi)**, en iyisi **1080×1920**. Başka boyutta da çalışır ama ekranı dolduracak şekilde büyütülür, kenarlardan kırpılır.
- Format **MP4 (H.264)**. Telefonun normal çektiği video genelde uygundur. iPhone'da "Ayarlar → Kamera → Formatlar → **En Uyumlu**" seçili olsun.
- Video **sürekli döner (loop)**. Sonu ile başı birbirine benzerse geçiş fark edilmez. Kamera sabit (tripod) olursa yazı köprüde daha iyi durur, çünkü yazı videodaki köprüyü takip etmez, ekranda sabit kalır.

### Kalıcı yol (önerilen)
1. Klasörde **`video`** klasörünü aç.
2. İçindeki **`kopru_loop.mp4`** dosyasının adını **`kopru_loop_eski.mp4`** yap (yedek dursun).
3. Kendi videonu bu klasöre kopyala ve adını tam olarak **`kopru_loop.mp4`** yap.
4. Panelde **🏙️ Arka plan ve şehir → 🌉 Sahne → Sahne** listesinden **"Boğaz köprüsü (video)"** seç.
5. Oyun penceresini yenile ya da oyunu kapatıp aç. Artık senin videon görünür.

### Hızlı deneme yolu
Panelde **🎬 Özel video ve arka plan → Kendi arka planın** kısmından videoyu seçebilirsin. Hemen görünür ama **oyun yeniden açılınca gider**. Sadece denemek için kullan. Kalıcı olsun istiyorsan yukarıdaki yolu kullan.

---

## 3. Yazıyı köprüye oturt (en önemli ayar)

Videon değişince yazı köprünün üstünde yanlış yerde durur. Bunu **Mesh** ile düzeltirsin:

1. Panelin en üstündeki **📐 Mesh ayarla** düğmesine bas.
2. Oyun penceresinde çizgili bir kutu ve "ÖRNEK ♥ YAZI" çıkar. Kutuyu fareyle köprüye oturt:
   - **Kutunun içinden** tutup sürükle: bütün kutu taşınır.
   - **Köşeler**: boyu ve açıyı değiştirir. Köprü eğikse köşelerle kutuyu köprünün eğimine getir.
   - **Sol ve sağ kenar**: yazının başladığı ve bittiği yer.
   - **Üst ve alt kenar**: yazının yüksekliği.
   - **Ok tuşları**: kutuyu ince kaydırır (Shift + ok = daha hızlı).
3. **Kırmızı çizgi** köprünün üst kenarı, **turuncu çizgi** alt kenarıdır. Bunları da köprünün gerçek kenarlarına sürükle. Böylece yazı köprüden taşmaz, gökyüzüne yazılmaz.
4. Bitince panelde **✓ Bitti** de (ya da oyun penceresinde **Enter**). Ayar otomatik kaydedilir.
5. Beğenmezsen **↺ Sıfırla** ile sahnenin ilk ayarına dönersin.

> İpucu: Önce kutuyu kabaca köprüye taşı, sonra köşelerle açıyı ver, en son kenarları ince ayarla.

---

## 4. Diğer işe yarar ayarlar (panelde)

| Bölüm | Ne işe yarar |
|---|---|
| **📐 Köprüye oturtma** | "Yazı köprünün alnından taşmasın" ve "alt kenarının altında görünmesin" kutuları. Açık kalsın. Yazı köprünün dışına taşıyorsa bunlara bak. |
| **🎥 Kamera açısı** | Videoyu yakınlaştırma ve kaydırma. Köprü çok küçük görünüyorsa biraz yaklaştır. **Bunu değiştirirsen Mesh'i tekrar ayarla.** |
| **✨ Lazer yazı** | Lazerin rengi, parlaklığı, yazı tipi, ışın tipi. |
| **↔ Hareket ve boyut** | Yazı kayarak mı gelsin, sabit mi dursun, ne kadar büyük olsun. |
| **💡 Köprünün ışıkları** | Köprüdeki LED efektleri. Kendi videonda köprünün ışıkları zaten varsa bunları kısabilir ya da kapatabilirsin. |
| **🌊 Su ve dalgalar / 🌦️ Hava durumu / 🛥️ Tekne** | Videonun altına eklenen deniz, yağmur, tekne korkuluğu. Videonda deniz zaten varsa sade bırak. |
| **🔊 Ses** | Su, rüzgar, şehir sesleri. |
| **🧪 Test (yayın olmadan dene)** | Canlı yayın açmadan deneme yazısı gönderip nasıl göründüğüne bakarsın. |
| **✍️ Yazı yaz** | Elle köprüye yazı yazdırma. |

---

## 5. Sık sorunlar

- **"Arka plan videosu açılamadı" yazıyor:** `video/kopru_loop.mp4` dosyası yok ya da adı yanlış. Uzantının `.mp4.mp4` olmadığına bak (Windows'ta "Dosya adı uzantıları"nı aç).
- **Video siyah / donuk:** Video H.264 değil (iPhone HEVC olabilir). Telefonda "En Uyumlu" ile tekrar çek ya da videoyu bir dönüştürücüyle MP4 H.264'e çevir.
- **Yazı köprüde kayıyor gibi:** Video titriyor ya da kamera hareket ediyor. Sabit (tripod) çekim kullan.
- **Panel açılmıyor:** Önce `KopruLazer.exe` açık olmalı. Adres: `http://localhost:8765/panel.html`
- **"Kıyı – kendi çekimimiz" sahnesi açılmıyor:** O sahnenin videoları çok büyük olduğu için bu pakette yok. Onun yerine "Boğaz köprüsü (video)" sahnesini kullan.
