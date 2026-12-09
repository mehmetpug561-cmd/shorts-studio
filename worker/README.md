# Panel sunucusu (Cloudflare Worker)

Panelin "Tamam" düğmesi bu Worker'a istek atar. Worker GitHub iş akışını
tetikler. Jeton sadece Worker içinde durur, sayfaya yazılmaz.

## Ne gerekir

- Ücretsiz Cloudflare hesabı
- `wrangler` komutu (yerel bilgisayar) veya Cloudflare paneli
- GitHub ince jetonu (fine-grained token): yalnız `shorts-studio` deposu,
  izin: **Actions: Read and write** ve **Contents: Read**

## Kurulum (5 adım)

1. GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token.
   Depo: `shorts-studio`. İzinler: Actions (read/write), Contents (read).
2. Cloudflare → Workers & Pages → Create → Worker. Ad: `shorts-studio-panel`.
3. Worker → Settings → Variables → Add:
   - `GITHUB_TOKEN` (secret olarak işaretle): 1. adımdaki jeton
   - `GITHUB_OWNER` = `mehmetpug561-cmd`
   - `GITHUB_REPO` = `shorts-studio`
   - `PAGES_URL` = `https://mehmetpug561-cmd.github.io/shorts-studio`
4. Worker → Edit code: bu klasördeki `index.js` içeriğini yapıştır, Deploy.
5. Worker adresini (`https://shorts-studio-panel.<hesap>.workers.dev`) `config.json`
   içindeki `api.worker_url` alanına yaz, `main` dalına işle.

Alternatif: `wrangler deploy` (wrangler.toml hazır).

```bash
cd worker
npx wrangler deploy
npx wrangler secret put GITHUB_TOKEN
```

## Yollar

| Yol | Ne yapar |
| --- | --- |
| `POST /start` | `{kind:"clip", url, count, start, end}` veya `{kind:"video", topic}` veya `{kind:"watch"}` ile iş akışı tetikler. |
| `GET /status` | Son klip, video ve kanal çalışmasının durumunu ve yayındaki klipleri döndürür. |

## Notlar

- Worker ücretsiz planı günde 100.000 isteğe kadar yeter.
- Jetonu asla `index.js` içine veya depoya yazmayın.
- Panel herkese açıksa `PANEL_KEY` değişkeni ekleyip panelin `x-panel-key`
  başlığı göndermesini sağlayın. Bu sürümde panel anahtarı kullanmıyor.
