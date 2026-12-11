"""Yayınlanan paneli ilerleme sürümüne çevirir.

publish.py index.html'i üretir. Bu betik yayından önce:
1. assets/panel-live.js dosyasını site köküne kopyalar.
2. index.html içindeki eski ilerleme döngüsünü watchProgress çağrısına çevirir.
3. </body> öncesine panel-live.js script etiketini ekler.
4. Yüz kamerası seçeneklerine "Oto" ekler ve varsayılanı oto yapar.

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

FACE_OLD = """        <button class="chip" data-value="sol-ust">Sol üst</button>"""
FACE_NEW = """        <button class="chip active" data-value="oto">Oto</button>
        <button class="chip" data-value="sol-ust">Sol üst</button>"""
FACE_ACTIVE_OLD = """        <button class="chip active" data-value="kapali">Kapalı</button>"""
FACE_ACTIVE_NEW = """        <button class="chip" data-value="kapali">Kapalı</button>"""
FACE_STATE_OLD = "const faceState = { value: 'kapali', size: 0.4 };"
FACE_STATE_NEW = "const faceState = { value: 'oto', size: 0.4 };"


def patch(site: Path) -> None:
    index = site / "index.html"
    page = index.read_text(encoding="utf-8")
    asset = ROOT / "assets" / "panel-live.js"
    target = site / "panel-live.js"
    shutil.copy2(asset, target)

    if CLIP_OLD in page:
        page = page.replace(CLIP_OLD, CLIP_NEW)
    elif "watchProgress" not in page:
        raise SystemExit("panel: klip ilerleme döngüsü bulunamadı")

    if VIDEO_OLD in page:
        page = page.replace(VIDEO_OLD, VIDEO_NEW)
    elif "watchProgress" not in page:
        raise SystemExit("panel: video ilerleme çağrısı bulunamadı")

    # Yüz modu: varsayılan "Oto" (yüz tüm karede aranır).
    if 'data-value="oto"' not in page:
        if FACE_OLD not in page:
            raise SystemExit("panel: yüz kamerası seçenekleri bulunamadı")
        page = page.replace(FACE_OLD, FACE_NEW, 1)
        page = page.replace(FACE_ACTIVE_OLD, FACE_ACTIVE_NEW, 1)
        page = page.replace(FACE_STATE_OLD, FACE_STATE_NEW, 1)

    if "panel-live.js" not in page:
        if "</body>" not in page:
            raise SystemExit("panel: </body> bulunamadı")
        page = page.replace("</body>", SCRIPT_TAG)
    index.write_text(page, encoding="utf-8")
    print("panel: ilerleme 2 sn'de bir; son güncelleme yazısı; yüz modu oto")


def main() -> int:
    site = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "site"
    patch(site)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
