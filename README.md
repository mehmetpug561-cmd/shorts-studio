# Türkçe Shorts Üretim Hattı

Bu araç tek komutla dikey (1080x1920) bir YouTube Shorts videosu üretir:
senaryo, Türkçe seslendirme, altyazı, arka plan görselleri, hafif müzik ve tek
bir mp4 dosyası. Ayrıca bir video linkinden en çekici yerleri bulup dikey
klip kesen bir araç vardır.

Bu sürüm **sadece üretim** yapar. YouTube'a yükleme, OAuth veya zamanlama yoktur.

## Neler gerekir

- Python 3.10 veya daha yeni
- `ffmpeg` ve `ffprobe`
- İnternet bağlantısı (seslendirme ve video indirme için; görseller ve müzik
  yerel üretilir)
- Ücretli API veya anahtar gerekmez

### ffmpeg

Sistemde ffmpeg varsa araç onu kullanır. Root yetkisi yoksa `setup.sh`
statik ffmpeg'i `tools/` klasörüne indirir ve araç oradan kullanır.

Ubuntu/Debian'da sistem kurulumu:

```bash
sudo apt-get update && sudo apt-get install -y ffmpeg
```

## Kurulum

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./setup.sh          # ffmpeg yoksa indirir, fontu indirir, pip paketlerini kurar
```

Paketler: `edge-tts` (seslendirme), `Pillow` (görsel ve yazı), `yt-dlp`
(video indirme). Klip Kesici için ayrıca `ffmpeg` ve `ffprobe` gerekir.
İsteğe bağlı: `faster-whisper` (altyazı).

`setup.sh` çalıştırmak zorunlu değildir; ffmpeg PATH'te ise gerek yoktur.

## Kullanım

Konu vererek:

```bash
python make_video.py --topic "Bermuda Şeytan Üçgeni"
```

Konu vermeden (sıradaki konu `topics.json` içinden seçilir):

```bash
python make_video.py
```

Sıradaki konu, `videos/` altında klasörü olmayan ilk konudur. Tüm konular
kullanıldıysa baştan başlar.

Seçenekler:

| Seçenek | Açıklama |
| --- | --- |
| `--topic "..."` | Konu. Boşsa sıradaki konu alınır. |
| `--voice kadin\|erkek` | Ses. `kadin` = tr-TR-EmelNeural, `erkek` = tr-TR-AhmetNeural. |
| `--no-music` | Arka plan müziğini kapatır. |
| `--seed N` | Görseller için rastgelelik tohumu. |
| `--out-root DIR` | Çıktı klasörü (varsayılan `videos/`). |
| `--keep-temp` | Ara dosyaları `tmp/work/<slug>/` altında bırakır. |

## Web arayüzü (telefon/bilgisayar tarayıcısı)

```bash
python3 web/server.py        # http://<makine>:8000
PORT=8000 python3 web/server.py
```

Sayfada konu alanı, "Video üret" düğmesi, durum yazısı ve bitince video
oynatıcı + indirme bağlantısı vardır. Üretim yaklaşık 2 dakika sürer; sayfa
donmaz, durum her 2 saniyede sorulur.

Aynı anda tek video üretilir. Üretim sürerken gelen ikinci istek `409` alır ve
"Zaten bir video üretiliyor" yazar.

Uç noktalar: `POST /api/jobs` (`{"topic": "..."}`), `GET /api/jobs/<id>`,
`GET /video/<slug>.mp4`, `GET /download/<slug>.mp4`.

## Klip Kesici

Var olan bir videodan en çekici yerleri bulup dikey klip keser.

Sayfa: `http://<makine>:8000/klip` (üstteki "Klip Kesici" bağlantısı).

Ayarlar:

- **Klip sayısı:** 1, 2, 4, 6, 10, 25. Varsayılan 4.
- **Klip uzunluğu:** 0-20, 10-30, 20-45, 10-60, 30-90 sn veya serbest
  (alt/üst saniye elle). Varsayılan 10-60 sn.
- **Tamam:** işlem başlar. Durum yüzde ve adım adım yazılır:
  video indiriliyor → ses analiz ediliyor → klipler kesiliyor → altyazı basılıyor.

Çıktı: `output/<video-adı>/clip_01.mp4 ...` ve her klip için
`clip_01.txt` (başlangıç, bitiş, puan, neden seçildi). Hepsi `clips.zip`
ve `info.json` içinde. Sayfada her klip için oynatıcı ve indirme düğmesi var.

### Nasıl seçiliyor

Her 0,25 saniyelik bölüm üç ölçümle puanlanır:

1. **Ses:** RMS ses seviyesi ve ani yükselmeler (bağırma, gülme, tepki).
2. **Görüntü:** sahne değişimi yoğunluğu ve hareket miktarı.
3. **Konuşma:** Whisper varsa kelime hızı, ünlem ve soru işaretleri.

Ağırlıklar: konuşma varsa ses 0,40 · görüntü 0,30 · konuşma 0,30.
Whisper yoksa ses 0,55 · görüntü 0,45. Boş/düz kareler (logo kartı,
siyah ekran) puan kaybeder. Puan 3 saniyelik pencere ile yumuşatılır.
Seçilen klipler çakışmaz, seçilen süre aralığına uyar ve Whisper varsa
başlangıç/bitiş bir kelimeye yaslanır. Açılış ve kapanış 2 saniyesi atlanır.

### Edit

Dikey 9:16 (1080x1920), kaynağa göre merkez kırpma (hareketin yoğun olduğu
taraf), %6 zoom ve hafif sürüklenme, üstte 1-2 kelimelik büyük kanca yazısı,
altyazı (Whisper varsa, 3 kelimelik gruplar), ses `loudnorm` ile -16 LUFS'a
normalize edilir. Siyah bantlar otomatik kesilir.

### Whisper (isteğe bağlı)

Altyazı ve konuşma analizi için:

```bash
pip install faster-whisper
```

Kurulmazsa klip altyazısız üretilir ve sayfa bunu yazar. İlk çalıştırmada
model indirilir (internet gerekir).

### Notlar

- **Sadece hakkına sahip olduğun videoları işle.** İndirdiğin videoyu
  paylaşmadan önce kullanım iznini kontrol et.
- YouTube bazen veri merkezi IP'lerinden indirmeye izin vermez
  ("Sign in to confirm you're not a bot"). Ev internetinde genelde çalışır.
  Gerekirse `yt-dlp --cookies-from-browser firefox <link>` ile çerez verilebilir.
- Link herkese açık olmalı. Giriş isteyen siteler desteklenmez.

### Klip kesici komut satırı

```bash
python3 make_clips.py --url "https://..." --count 2 --min 10 --max 60
```

### Klip kes: GitHub Actions

`.github/workflows/make-clips.yml` aynı işi telefondan yapar:

1. `https://github.com/<kullanıcı>/shorts-studio/actions/workflows/make-clips.yml`
2. **Run workflow** düğmesine bas.
3. Video linkini yapıştır, klip sayısını ve süre aralığını seç.
4. İş bitince **klipler** artifact'ını indir. İçinde `clip_01.mp4`... ve
   `clips.zip` vardır.

Not: GitHub sunucularından YouTube indirmesi bazen engellenir. Video linki
herkese açık olmalı.

## Telefondan tek dokunuş (GitHub Actions)

Bilgisayar olmadan üretim için hazır iş akışı: `.github/workflows/make-video.yml`.

1. `https://github.com/mehmetpug561-cmd/shorts-studio/actions/workflows/make-video.yml`
   adresini aç.
2. **Run workflow** düğmesine bas. Konu alanını boş bırakırsan sıradaki konu
   seçilir.
3. İş bitince sayfadaki **shorts-video** artifact'ının zip dosyasını indir.
   İçinde `video.mp4`, `script.txt` ve `metadata.json` vardır.

İş akışı ffmpeg'i kurar, fontu indirir, videoyu üretir ve çıktıyı 14 gün saklar.

## Çıktılar

```
videos/<slug>/
├── video.mp4        # 1080x1920, 30-45 sn, altyazı gömülü
├── script.txt       # kanca, gövde, kapanış sorusu
└── metadata.json    # başlık, açıklama, etiketler, süre, çözünürlük
```

## Hat nasıl çalışır

1. **Senaryo** – `topics.json` içindeki hazır konulardan kanca + 5-6 kısa
   cümle + kapanış sorusu alınır. Konu listede yoksa uydurma tarih, isim veya
   sayı yazmayan güvenli bir şablon kullanılır.
2. **Seslendirme** – `edge-tts` ile Türkçe ses. Kelime zamanlamaları
   `WordBoundary` olaylarından alınır. Süre 30-45 saniyeye yaklaşsın diye
   konuşma hızı otomatik ayarlanır.
3. **Altyazı** – 2-3 kelimelik sabit gruplar, büyük ve okunur font,
   alt-orta bölgede. ASS dosyası ffmpeg `ass` filtresi ile videoya gömülür.
   Animasyon ve kelime vurgusu yoktur.
4. **Görseller** – Pillow ile tamamen yerel üretilir (yıldız, halka, ızgara,
   topoğrafya, yağmur, geometri temaları). Stok görsel servisi gerekmez.
5. **Kurgu** – Her 2-3 saniyede yeni sahne, Ken Burns zoom, yumuşak geçişler
   (ffmpeg `xfade`).
6. **Ses** – Seslendirme ve ffmpeg ile üretilen hafif müzik `amix` ile
   birleştirilir; müzik video sonunda kısılır.
7. **Meta veri** – Başlık, açıklama, etiketler ve hashtag'ler üretilip
   `metadata.json` içine yazılır.

## Konu ekleme

`topics.json` içine yeni bir kayıt ekleyin:

```json
{
  "title": "Konu adı",
  "aliases": ["kisa ad"],
  "hook": "İlk 2 saniyede sorulan merak sorusu.",
  "lines": ["Kısa cümle.", "Kısa cümle.", "Kısa cümle."],
  "closing": "Kapanış sorusu? Yorumlara yazın.",
  "video_title": "YouTube başlığı",
  "tags": ["etiket bir", "etiket iki"]
}
```

Cümleleri doğrulanabilir ve genel tutun. Emin olmadığınız tarih, isim veya
sayı yazmayın.

`topics.txt` dosyasına sadece konu adı yazabilirsiniz; bu konular güvenli
şablonla işlenir.

## Yerel font

`assets/fonts/ArchivoBlack-Regular.ttf` (SIL Open Font License) altyazı için
kullanılır. Dosya repoda tutulmaz; `setup.sh` Google Fonts'tan indirir.
Sadece font için: `bash setup.sh --font-only`. `assets/fonts.conf` libass'in
fontu bulması için otomatik yazılır.

## Sorun giderme

- **"ffmpeg bulunamadı"** – ffmpeg kurun veya `./setup.sh` çalıştırın.
- **Seslendirme hatası** – edge-tts internet ister, anahtar istemez. Bağlantı
  yoksa araç video üretmez ve hata verir (sessiz video üretmez).
- **Videoda altyazı görünmüyor** – `assets/fonts/ArchivoBlack-Regular.ttf`
  dosyasının var olduğundan emin olun.
- **Süre 30 saniyenin altında** – `topics.json` kaydına bir cümle ekleyin.

## Lisans notu

Üretilen müzik ve görseller bu araç tarafından yerel olarak oluşturulur.
Seslendirme edge-tts üzerinden Microsoft'un çevrimiçi ses servisini kullanır;
ticari kullanım koşullarını kendi sorumluluğunuzda kontrol edin.
