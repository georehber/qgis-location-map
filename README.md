# GeoRehber Lokasyon Haritası (GeoRehber Location Map)

Bir veya birden çok alan için yükseklik sınıfları, gölgelendirme ve baskıya hazır sayfa düzeni hazırlayan QGIS eklentisi.

![Kemalpaşa örneği](docs/ornek_kemalpasa.png)

Tek seferde altı ilçe, ortak yükseklik sınıflarıyla:

![Altı ilçe](docs/toplu.png)

## Özellikler

- Alanlar listeden işaretlenir, aranır veya haritadaki seçimden alınır. Aynı adı taşıyan objeler diğer sütunlarıyla ayırt edilir.
- Birden çok alan işaretlenirse her biri için ayrı harita hazırlanır. Haritalar karşılaştırma için aynı yükseklik sınıflarını kullanabilir ve tek PDF'te toplanabilir.
- DEM alana göre kesilir. Derece birimli (ör. EPSG:4326) ve Web Mercator DEM'ler alanın UTM zonuna dönüştürülür.
- Yükseklik doğal kırılmalar (Jenks) ile 3-7 sınıfa ayrılır, sınıf sınırları okunaklı değerlere yuvarlanır.
- Sayfa: A4 veya A3, yatay veya dikey. Ölçek yuvarlak bir değere ayarlanır (ör. 1:250.000).
- Renkler: klasik yükselti, renk körlüğüne uygun (cividis) veya siyah beyaz baskı.
- Haritada başlık, lejant, yön oku, sayısal ölçek, ölçek çubuğu, koordinat ızgarası, konum haritası ve alt bilgi bulunur. Alan bilgisi (yüzölçümü, en düşük, ortalama ve en yüksek yükseklik), komşu alanlar ve dış çerçeve isteğe bağlıdır.
- Harita yazıları Türkçe veya İngilizce olabilir. Pencere dili de alttaki bağlantıyla değiştirilir.
- İşlem arka planda çalışır ve iptal edilebilir. Var olan dosyaların üzerine sormadan yazılmaz.
- DEM alanın bir bölümünü kapsamıyorsa uyarı verilir.
- Projedeki diğer katmanlar, seçim ve proje koordinat sistemi değişmez.
- İsteğe bağlı olarak 300 dpi PNG ve PDF dışa aktarılır.

![Eklenti penceresi](docs/dialog.png)

A4 dikey, renk körlüğüne uygun renkler, İngilizce harita:

![Dikey sayfa](docs/ornek_dikey.png)

## Kurulum

- QGIS içinden: Eklentiler > Eklentileri Yönet ve Kur > "GeoRehber" araması.
- ZIP ile: [Releases](https://github.com/georehber/qgis-location-map/releases) sayfasındaki ZIP dosyası, Eklentiler > Eklentileri Yönet ve Kur > ZIP'ten Kur.

Gereksinim: QGIS 3.34 veya üstü, QGIS 4.x. Ek Python paketi gerekmez; yalnızca QGIS ile gelen GDAL ve NumPy kullanılır.

## Kullanım

1. GeoRehber > Lokasyon Haritası
2. DEM, poligon katmanı ve ad alanı seçilir, listeden alanlar işaretlenir.
3. Başlık, sayfa, renkler ve gösterilecek öğeler ayarlanır, çıktı klasörü seçilir.
4. Çalıştır. Tek haritada sayfa düzeni tasarımcısı açılır, birden çok haritada düzenler Proje menüsünden açılır.

Çıktı klasörüne yazılan dosyalar: `<alan>_alan.gpkg`, `<alan>_dem.tif`, `<alan>_hillshade.tif` ve seçildiyse `<alan>_lokasyon_haritasi.png/.pdf`. Tek PDF: `lokasyon_haritalari.pdf`.

## Geliştirme

```
pytest tests
python-qgis.bat tests\qgis_integration.py
python scripts/build_zip.py
```

## Lisans

Örnek haritalardaki yükseklik verisi: Copernicus DEM GLO-30, © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved.

GPL-2.0-or-later. Bkz. [LICENSE](LICENSE).

## English

QGIS plugin that builds print-ready location maps for one or many polygons and a DEM: clipped DEM classified with natural breaks, hillshade, legend, round numeric scale, scale bar, north arrow, coordinate grid, area facts, neighbouring areas and inset map. Several maps can share classes and be combined into one PDF. A4 or A3, three palettes, map text and interface in English or Turkish. DEMs in degrees or Web Mercator are measured in the local UTM zone. QGIS 3.34+ and 4.x, no extra dependencies.

![English interface](docs/dialog_en.png)
