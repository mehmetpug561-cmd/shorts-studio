"""Yayınlanan paneli ilerleme sürümüne çevirir.

publish.py index.html'i üretir. Bu betik yayından önce:
1. assets/panel-live.js dosyasını site köküne kopyalar.
2. index.html içindeki eski ilerleme döngüsünü watchProgress çağrısına çevirir.
3. </body> öncesine panel-live.js script etiketini ekler.

Beklenen metin bulunamazsa hata verir; sessizce geçmez.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRIPT_TAG = '<script src="./panel-live.js"></script>\n</body>'

CLIP_OLD = """    for (let i = 0; i < 360; i += 1) {
      let data;
      try { data = await call('/progress'); } catch (e) { txt.textContent = 'Durum alınamadı: ' + e.message; await sleep(5000); continue; }
      const pct = Math.max(0, Math.min(100, Number(data.percent || 0)));
      bar.style.width = pct + '%';
      txt.textContent = (data.message || 'Çalışıyor') + ' · %' + pct;
      if (pct >= 100) {
        note(box, 'Bitti. Sonuç yayında.', 'ok');
        setTimeout(() => { location.reload(); }, 4000);
        break;
      }
      if (data.run && data.run.conclusion && data.run.conclusion !== 'success') {
        note(box, 'Çalışma ' + data.run.conclusion + '. ' + (data.run.url || ''), 'err');
        break;
      }
      await sleep(5000);
    }"""

CLIP_NEW = """    await window.watchProgress({ kind: 'clip', box, bar, txt });"""

VIDEO_OLD = """    await poll(box, 'video');"""
VIDEO_NEW = """    await window.watchProgress({ kind: 'video', box });"""


def patch(site: Path) -> None:
    index = site / "index.html"
    page = index.read_text(encoding="utf-8")
    asset = ROOT / "assets" / "panel-live.js"
    target = site / "panel-live.js"
    shutil.copy2(asset, target)

    if CLIP_OLD not in page:
        raise SystemExit("panel: klip ilerleme döngüsü bulunamadı")
    page = page.replace(CLIP_OLD, CLIP_NEW)

    if VIDEO_OLD not in page:
        raise SystemExit("panel: video ilerleme çağrısı bulunamadı")
    page = page.replace(VIDEO_OLD, VIDEO_NEW)

    if "panel-live.js" not in page:
        if "</body>" not in page:
            raise SystemExit("panel: </body> bulunamadı")
        page = page.replace("</body>", SCRIPT_TAG)
    index.write_text(page, encoding="utf-8")
    print("panel: ilerleme 2 sn'de bir; son güncelleme yazısı eklendi")


def main() -> int:
    site = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "site"
    patch(site)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
