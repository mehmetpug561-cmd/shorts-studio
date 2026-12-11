# Türkçe Shorts Üretim Hattı

Bu araç tek komutla dikey (1080x1920) bir YouTube Shorts videosu üretir:
senaryo, Türkçe seslendirme, kelime kelime altyazı, arka plan görselleri,
hafif müzik ve tek bir mp4 dosyası.

Her gün 09:00'da (İstanbul) otomatik bir video üretilir ve yayınlanır.

**Kalıcı sayfa:** https://mehmetpug561-cmd.github.io/shorts-studio/

Bu sürüm YouTube'a yükleme yapmaz. Yayın GitHub Pages üzerindedir ve ücretsizdir.

## Neler gerekir

- Python 3.10 veya daha yeni
- `ffmpeg` ve `ffprobe`
- İnternet bağlantısı (seslendirme için; görseller ve müzik yerel üretilir)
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
./setup.sh          # ffmpeg yoksa indirir, pip paketlerini kurar
```

Paketler: `edge-tts` (seslendirme), `Pillow` (görsel ve yazı).
Klip Kesici için ayrıca `ffmpeg` ve `ffprobe` gerekir.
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

Sıradaki konu, `topics.json` içindeki `used` listesinde olmayan ilk konudur.
Tüm konular kullanıldıysa sıra baştan başlar. GitHub Actions bu listeden her
gün bir konu seçer ve kullandığı konuyu listeye ekler, böylece aynı konu
tekrar etmez.

Sırayı elle görmek veya sıfırlamak için:

```bash
python3 rotate_topic.py            # sıradaki konu (dosya değişmez)
python3 rotate_topic.py --reset    # kullanılan konu listesini sıfırlar
```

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
kendini yenilemez, durum her 2 saniyede sorulur.

Aynı anda tek video üretilir. Üretim sürerken gelen ikinci istek `409` alır ve
"Zaten bir video üretiliyor" yazar.

Uç noktalar: `POST /api/jobs` (`{"topic": "..."}`), `GET /api/jobs/<id>`,
`GET /video/<slug>.mp4`, `GET /download/<slug>.mp4`.

## Klip Kesici

Var olan bir videodan en çekici yerleri bulup dikey klip keser.

**Doğrudan video dosyası linki** (mp4, webm, mov, m4v, mkv) ve **YouTube
linki** çalışır. YouTube ve benzeri sayfa linkleri `yt-dlp` ile indirilir;
`yt-dlp` kurulu değilse yalnız doğrudan dosya linki kullanılır.

Çalışan örnek link: `https://media.w3.org/2010/05/sintel/trailer.mp4`

İndirme üç kez denenir ve yarıda kalırsa kaldığı yerden devam eder.
Link çalışmazsa iş tek satır hata ile durur.

Sayfa: `http://<makine>:8000/klip` (üstteki "Klip Kesici" bağlantısı).

Ayarlar:

- **Klip sayısı:** 1, 2, 4, 6, 10, 25. Varsayılan 4.
- **Klip uzunluğu:** 0-20, 10-30, 20-45, 10-60, 30-90 sn veya serbest
  (alt/üst saniye elle). Varsayılan 10-60 sn.
- **Kanca yazısı:** isteğe bağlı. Boş kalırsa kanca klibin ilk cümlesinden
  üretilir.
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

Dikey 9:16 (1080x1920), oyun alanı hareketin yoğun olduğu tarafa göre
kırpılır. Siyah bantlar otomatik kesilir.

Yüz kamerası açıksa üstte 700 piksel yüz paneli olur. Araç klibin içinden
kareler örnekler, yüzü YuNet ile bulur ve panel yüzü **klip boyunca izler**;
yüz bulunamazsa seçilen köşe kullanılır. Yüz boyutu seçimi panelin yakınlığını
değiştirir. Kanca yazısı üstte büyük ve vurgu renginde görünür.

Altyazı 3 kelimelik gruplar halindedir ve **kelime kelime dolar**: konuşulan
kelime vurgu renginden beyaza döner. Ses `loudnorm` ile -16 LUFS'a normalize
edilir.

### Kalite kontrolü

Her klip üretimden sonra denetlenir: çözünürlük 1080x1920 mi, süre doğru mu,
siyah kare oranı yüksek mi, ses var mı. Ayrıca klipten bir örnek kare
(`clip_01_frame.jpg`) çıkarılır. Çözünürlük, süre veya siyah kare kontrolü
düşerse iş net bir hata mesajı ile durur. Sonuçlar `info.json` içinde ve
sayfada görünür.

### Whisper (isteğe bağlı)

Altyazı ve konuşma analizi için:

```bash
pip install faster-whisper
```

Kurulmazsa klip altyazısız üretilir ve sayfa bunu yazar. İlk çalıştırmada
model indirilir (internet gerekir). Dil otomatik bulunur; sabitlemek için
`WHISPER_LANG=tr` ortam değişkenini kullan.

### Notlar

- **Sadece hakkına sahip olduğun videoları işle.** İndirdiğin videoyu
  paylaşmadan önce kullanım iznini kontrol et.
- Link herkese açık olmalı. Giriş isteyen siteler desteklenmez; YouTube
  linkleri `yt-dlp` ile indirilir.
- Dosya en çok 2000 MB olabilir.

### Klip kesici komut satırı

```bash
python3 make_clips.py --url "https://..." --count 2 --min 10 --max 60
```

### Klip kes: GitHub Actions

`.github/workflows/make-clips.yml` aynı işi telefondan yapar:

1. `https://github.com/<kullanıcı>/shorts-studio/actions/workflows/make-clips.yml`
2. **Run workflow** düğmesine bas.
3. Video linkini yapıştır (doğrudan dosya veya YouTube), klip sayısını, süre
   aralığını ve istersen kanca yazısını seç.
   Örnek: `https://media.w3.org/2010/05/sintel/trailer.mp4`
4. İş bitince **klipler** artifact'ını indir. İçinde `clip_01.mp4`... ve
   `clips.zip` vardır.

Klipler kalıcı sayfada da yayınlanır (`.../shorts-studio/#` sayfasının altında
"Son klipler" bölümü). Son 5 klip çalışması tutulur; daha eskiler silinir.

## Günlük otomatik üretim ve kalıcı sayfa

İş akışı `.github/workflows/make-video.yml` her gün **06:00 UTC (09:00 İstanbul)**
çalışır. Elle çalıştırma da vardır.

**Kalıcı sayfa:** https://mehmetpug561-cmd.github.io/shorts-studio/

Bu sayfa GitHub Pages üzerindedir, giriş istemez, telefondan açılır ve ücretsizdir.
En yeni video en üsttedir. Her videoda oynatıcı, indirme düğmesi, tarih ve
senaryo bağlantısı vardır. Koyu tema dikey ekran için tasarlandı.

### Günlük akış

1. Sıradaki konu `topics.json` içinden seçilir (`rotate_topic.py`).
2. Video üretilir.
3. Konu, `topics.json` içindeki `used` listesine yazılır ve `main` dalına işlenir.
   Böylece aynı konu ertesi gün tekrar etmez. Liste bitince sıra baştan başlar.
4. Dosyalar `gh-pages` dalına yazılır: `videos/<tarih>-<slug>/video.mp4`,
   `script.txt`, `metadata.json`. `index.html` yeniden üretilir.
5. Sayfa birkaç saniye içinde güncellenir.

### Elle çalıştırma (telefon)

1. `https://github.com/mehmetpug561-cmd/shorts-studio/actions/workflows/make-video.yml`
   adresini açın.
2. **Run workflow** düğmesine basın. Konu alanını boş bırakırsanız sıradaki konu
   seçilir; konu yazarsanız konu sırası değişmez.
3. Haber e-postası gelince sayfayı açın. Video en üstte olur.

İndirme için beklemek istemezseniz, iş bitince **shorts-video** artifact'ını da
indirebilirsiniz (14 gün saklanır).

### Yayın boyutu

- Videolar: en yeni 30 video tutulur, daha eskiler `gh-pages` dalından silinir.
- Klipler: son 5 klip çalışması yayında kalır, daha eskiler silinir.
- `gh-pages` dalı küçük kalır; depo 1 GB sınırının çok altındadır.

### Sayfayı kendiniz üretmek

```bash
python3 publish.py --site site --kind video --source videos/<slug>
python3 publish.py --site site --kind clip  --source output/<slug>
```

`site/` klasörünü `gh-pages` dalına gönderirseniz sayfa güncellenir.

## Panel (tek sayfa)

Kalıcı sayfada dört sekme var: **Video üret**, **Klip kes**, **Kanal izle**,
**Videolar**. Telefondan açılır.

Düğmelerin çalışması için küçük bir sunucu gerekir: Cloudflare Worker
(ücretsiz). Kurulum adımları `worker/README.md` içinde. Sunucu adresi
`config.json` içindeki `api.worker_url` alanında durur.

Sunucu yoksa panel çökmez. "Sunucu bağlı değil" yazar. Yayınlanan videolar ve
klipler yine görünür ve oynatılır.

Sunucu varken panel ne yapar:

- **Klip kes:** video linki, klip sayısı (1/2/4/6/10/25), süre aralığı seçilir;
  **Tamam** düğmesi iş akışını başlatır. Durum sayfada yazar.
- **Video üret:** konu yazılır, **Tamam** düğmesi günlük video işini başlatır.
- **Kanal izle:** **Şimdi kontrol et** düğmesi kanalı hemen kontrol eder;
  yeni video varsa klip kesme işi başlar.

Jeton sadece Worker içinde durur. Sayfaya yazılmaz.

## Kanal izleme (saatte bir)

İş akışı `.github/workflows/watch-channel.yml` saatte bir çalışır.

1. Kanalın RSS beslemesini okur (`youtube.com/feeds/videos.xml`).
2. Son işlenen video kimliğini `state.json` ile karşılaştırır.
3. Yeni video yoksa hiçbir şey yapmaz ve çıkar.
4. Yeni video varsa **kaydeder**: başlık ve link iş özetinde görünür,
   video `state.json` dosyasına işlendi olarak yazılır.
5. Klip kesme işini (`make-clips.yml`) kendiliğinden başlatır: 2 klip,
   10-30 sn, yüz kamerası kapalı. Klip işi ayrı çalışır; bu iş hiçbir zaman
   kırmızıya düşmez.

Açmak için iki adım (telefondan):

1. GitHub'da `config.json` dosyasını aç, kalem düğmesine bas.
   `"channel_id": ""` satırına kanal kimliğini yaz. Örnek:
   `"channel_id": "UCLA_DiR1FfKNvjuUpBHmylQ"`. Aynı dosyada
   `"enabled": true` yap. Commit et.
2. İstersen hemen dene: Actions → **Kanal izle** → **Run workflow** → Run workflow.

Kanal kimliğini bulmak: kanal sayfasında **Paylaş → Kanalı kopyala** ya da
kanal adresindeki `channel/UC...` bölümü. `@ad` biçimi çalışmaz.

1. **Kanal izle** sekmesi kanalın yeni videosu var mı bakar. Varsa kaydeder ve
   klip kesme işini başlatır.

Klip kesmek için videoyu **Klip kes** sekmesine yapıştır (YouTube linki de olur).

## YouTube'a yükleme (varsayılan kapalı)

Yükleme adımı `youtube_upload.py` içinde hazır ama kapalıdır. Kimlik dosyaları
yoksa adım hiçbir şey yapmaz ve "YouTube bağlı değil" yazar.

- `youtube/client_secret.json` (Google Cloud OAuth istemcisi)
- `youtube/token.json` (izin verilmiş kullanıcı jetonu)

İki dosya da `youtube/` klasöründe ve `.gitignore` içinde. Kimlik yoksa hiçbir
video yüklenmez. Yükleme başlık, açıklama, etiket ve `#Shorts` ekler;
gizlilik `public` olur.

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
