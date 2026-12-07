# GeoRehber Lokasyon Haritası (GeoRehber Location Map)

Bir alan ve bir DEM seçildiğinde yükseklik sınıfları, gölgelendirme ve A4 yatay sayfa düzeni hazırlayan QGIS eklentisi.

![Örnek çıktı](docs/ornek_odemis.png)

## Özellikler

- Alan seçimi tam eşleşme ile yapılır. Aynı adı taşıyan birden fazla obje varsa liste gösterilir.
- DEM alana göre kesilir. Coğrafi koordinat sistemindeki DEM'ler (ör. EPSG:4326) alanın UTM zonuna dönüştürülür; gölgelendirme ve ölçek çubuğu metre cinsinden doğru hesaplanır.
- Yükseklik doğal kırılmalar (Jenks) ile 3-7 sınıfa ayrılır. Sınıf sınırları okunaklı değerlere yuvarlanır, lejantta aralık olarak yazılır (ör. "300 – 600 m").
- Sayfa düzeni: başlık, ana harita, lejant, yön oku, ölçek çubuğu, koordinat ızgarası, konum haritası ve alt bilgi şeridi. Konum haritası seçilen poligon katmanının tamamından üretilir, ek veri indirilmez.
- İşlem arka planda çalışır. İlerleme çubuğu ve iptal butonu vardır, iptal edilince yarım dosyalar silinir.
- Çıktılar "GeoRehber – <alan adı>" grubuna eklenir. Projedeki diğer katmanlar, seçim ve proje koordinat sistemi değişmez.
- İsteğe bağlı olarak 300 dpi PNG ve PDF dışa aktarılır.

![Eklenti penceresi](docs/dialog.png)

## Kurulum

- QGIS içinden: Eklentiler > Eklentileri Yönet ve Kur > "GeoRehber" araması (resmî depoda yayımlandıktan sonra).
- ZIP ile: [Releases](https://github.com/georehber/qgis-location-map/releases) sayfasındaki ZIP dosyası, Eklentiler > Eklentileri Yönet ve Kur > ZIP'ten Kur.

Gereksinim: QGIS 3.34 veya üstü, QGIS 4.x. Ek Python paketi gerekmez; yalnızca QGIS ile gelen GDAL ve NumPy kullanılır.

## Kullanım

1. GeoRehber > Lokasyon Haritası
2. Poligon katmanı, ad alanı, alan ve DEM seçilir.
3. Başlık, sınıf sayısı ve seçenekler ayarlanır, çıktı klasörü seçilir.
4. Çalıştır. Sayfa düzeni tamamlandığında sayfa düzeni tasarımcısı açılır.

Çıktı klasörüne yazılan dosyalar: `<alan>_alan.gpkg`, `<alan>_dem.tif`, `<alan>_hillshade.tif` ve seçildiyse `<alan>_lokasyon_haritasi.png/.pdf`.

## Geliştirme

```
pytest tests
python-qgis.bat tests\qgis_integration.py
python scripts/build_zip.py
```

## Lisans

GPL-2.0-or-later. Bkz. [LICENSE](LICENSE).

## English

QGIS plugin that builds a print-ready A4 location map for a polygon and a DEM: clipped DEM classified with natural breaks, hillshade, legend, scale bar, north arrow, coordinate grid, inset map and footer. Geographic DEMs are reprojected to the local UTM zone. Runs in the background with progress and cancel. QGIS 3.34+ and 4.x, no extra dependencies.
