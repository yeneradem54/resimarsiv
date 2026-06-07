# Fotoğraf & Video Arşivleyici ve Temizleyici

Bu proje, dağınık durumdaki fotoğraf ve video dosyalarınızı çekildikleri tarihe göre (yıl ve ay bazlı) düzenli klasörlere ayıran ve yinelenen (kopya) dosyaları tespit edip temizleyen modern, web arayüzlü bir Python uygulamasıdır. 

Kullanıcı dostu arayüzü sayesinde teknik bilgi gerektirmeden binlerce medya dosyasını saniyeler içinde organize edebilir ve disk alanından tasarruf edebilirsiniz.

---

## 🌟 Öne Çıkan Özellikler

- 📅 **Akıllı Tarih Analizi (EXIF & Dosya Adı)**:
  - Fotoğrafların çekim tarihi öncelikli olarak **EXIF metadata** verilerinden okunur.
  - EXIF verisi yoksa, dosya adındaki tarih şablonları (örneğin `20180825` veya `2018-08-25`) **düzenli ifadeler (Regex)** ile taranır.
  - Dosya adında da tarih yoksa, sistem üzerindeki en eski **oluşturulma/değiştirilme zamanı (ctime/mtime)** referans alınır.
- 📂 **Çakışma Önleme Sistemi**:
  - Hedef klasörde aynı isimde başka bir dosya varsa, üzerine yazmak yerine dosya adının sonuna otomatik olarak benzersiz bir sayaç eklenir (örn. `resim_1.jpg`, `resim_2.jpg`).
  - Dosyalar taşınırken veya kopyalanırken hiçbir veriniz kaybolmaz.
- 🔍 **Gelişmiş Yinelenen (Kopya) Dosya Analizi**:
  - **İçerik Tabanlı (MD5 Hash)**: Dosya boyutları ve benzersiz içerik imzalarına (hash) göre birebir kopyaları bulur.
  - **EXIF Çekim Saati Tabanlı**: Aynı tarihte ve saniyede çekilmiş benzer/kopya fotoğrafları tespit eder.
- 💻 **Modern Web Arayüzü (Glassmorphic Design)**:
  - Şık karanlık mod (dark mode), neon renk geçişleri ve modern tipografi.
  - **Chart.js** entegrasyonu ile medya türleri ve dosya dağılımlarını gösteren dinamik grafikler.
  - İşlem sırasında anlık güncellenen ilerleme çubukları (progress bars) ve durum bildirimleri.
- ⚙️ **Çoklu İş Parçacığı (Multi-threading)**:
  - Uzun süren tarama, arşivleme ve kopya silme işlemleri arka planda çalıştırılarak arayüzün kilitlenmesi engellenir.
- 📁 **Masaüstü Klasör Seçici**:
  - Kullanıcıların işletim sisteminin doğal klasör seçme penceresini kullanabilmesi için **Tkinter** diyalog penceresi entegrasyonu.

---

## 🛠️ Kullanılan Teknolojiler

- **Backend / Sunucu**: Python (Standart kütüphaneler: `http.server`, `socketserver`, `threading`, `queue`, `hashlib`)
- **Görüntü İşleme / EXIF**: Pillow (PIL kütüphanesi)
- **Frontend / Arayüz**: HTML5, Vanilla CSS3 (Custom Glassmorphism), Vanilla JavaScript, Chart.js
- **Yerel Entegrasyon**: Tkinter (Klasör seçim diyalogları için)

---

## 📥 Kurulum

1. Bilgisayarınızda **Python 3.x** yüklü olduğundan emin olun. (Yükleme sırasında *"Add Python to PATH"* seçeneğini işaretlemeyi unutmayın.)
2. Bu projeyi bilgisayarınıza indirin veya klonlayın.
3. Proje dizininde bir terminal (Komut İstemi / PowerShell) açarak gerekli bağımlılıkları yükleyin:

```bash
pip install -r requirements.txt
```

*(Not: Proje sadece görüntü işleme için `Pillow` kütüphanesine ihtiyaç duyar, diğer tüm bileşenler Python'ın kendi standart kütüphaneleridir.)*

---

## 🚀 Çalıştırma

Proje dizininde bulunan iki adet `.bat` dosyası ile sunucuyu kolayca yönetebilirsiniz:

### 1. Uygulamayı Başlatma (`start.bat`)
- `start.bat` dosyasına çift tıklayın.
- Arka planda bir Python sunucusu (`http://localhost:8000`) başlatılacak ve varsayılan web tarayıcınızda otomatik olarak uygulama arayüzü açılacaktır.

### 2. Uygulamayı Durdurma (`stop.bat`)
- Çalışan sunucuyu kapatmak için `stop.bat` dosyasına çift tıklamanız yeterlidir. Port 8000 üzerindeki Python sürecini tespit edip otomatik olarak sonlandıracaktır.

---

## 📖 Kullanım Kılavuzu

1. **Klasörleri Seçin**:
   - **Kaynak Klasör**: Düzenlemek istediğiniz dağınık fotoğrafların yer aldığı klasörü seçin.
   - **Hedef Klasör**: Düzenlenmiş ve arşivlenmiş fotoğrafların yıl/ay şeklinde kaydedileceği yeni veya boş bir klasör seçin.
2. **Analiz Edin**:
   - **"Kaynak Klasörü Tara"** butonuna basarak medya dosyalarınızı taratın.
   - Dosya sayıları, toplam boyut ve format dağılım grafikleri anında ekrana yansıyacaktır.
3. **Arşivlemeyi Başlatın**:
   - **"Arşivlemeyi Başlat"** butonuna tıklayarak kopyalama işlemini başlatın. İlerleme çubuğundan anlık durumu takip edebilirsiniz.
4. **Kopyaları Temizleyin**:
   - Üst menüden **"Kopya Dosya Tarayıcı"** sekmesine geçin.
   - İçerik veya EXIF tarihine göre kopyaları taratın.
   - Sistem, kopya dosyalardan en özgün olanı (örneğin sonu `_1` ile bitmeyen veya ismi daha kısa olanı) saklayıp diğerlerini silmeniz için listeler. Tek tıkla disk alanınızı boşaltabilirsiniz.

---

## 📄 Lisans
Bu proje kişisel arşiv düzenleme ihtiyaçları için geliştirilmiş olup, dilediğiniz gibi geliştirebilir, değiştirebilir ve kendi projelerinizde kullanabilirsiniz.
