"""Paneli Netlify fonksiyonlarına çevirir.

publish.py eski Worker yolunu üretir. Bu betik yayından sonra paneldeki
call() bloğunu /.netlify/functions yollarına çevirir. Fonksiyon yoksa
(404 ya da HTML yanıtı) eski Cloudflare Worker adresi yedek olarak kalır.

Kullanım: python3 panel_netlify.py site
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

NEW = r'''// Önce Netlify fonksiyonu denenir; o yoksa eski Cloudflare Worker yedeği kullanılır.
const WORKER_URL = String(P.worker || '').replace(/\/+$/, '');
const FN_BASE = '/.netlify/functions/';
const ROUTES = {
  clip: { fn: 'start-clip', worker: '/start' },
  video: { fn: 'start-video', worker: '/start' },
  watch: { fn: 'start-watch', worker: '/start' },
  status: { fn: 'status', worker: '/status' },
  progress: { fn: 'progress', worker: '/progress' },
  'progress-video': { fn: 'progress', query: '?workflow=make-video.yml', worker: '/progress?workflow=make-video.yml' },
};

// Eski panel kodu /progress, /status, /start yollarını kullanır; ikisi de çalışır.
function routeOf(name, body) {
  if (ROUTES[name]) return name;
  const text = String(name || '');
  if (text.indexOf('/status') === 0) return 'status';
  if (text.indexOf('/progress') === 0) {
    return text.indexOf('make-video') >= 0 ? 'progress-video' : 'progress';
  }
  const kind = body && body.kind;
  if (kind === 'video') return 'video';
  if (kind === 'watch') return 'watch';
  return 'clip';
}

function fallbackError(message) {
  const error = new Error(message);
  error.fallback = true;
  return error;
}

async function request(url, body) {
  let res;
  try {
    res = await fetch(url, {
      method: body ? 'POST' : 'GET',
      headers: body ? { 'content-type': 'application/json' } : {},
      body: body ? JSON.stringify(body) : undefined,
      cache: 'no-store',
    });
  } catch (e) {
    throw fallbackError('Ağ hatası: ' + e.message);
  }
  const type = res.headers.get('content-type') || '';
  let data = null;
  if (type.indexOf('json') >= 0) {
    try { data = await res.json(); } catch (e) { data = null; }
  }
  // Netlify fonksiyonu yoksa 404 ya da HTML döner; o zaman eski Worker denenir.
  if (!data && (res.status === 404 || type.indexOf('json') < 0)) {
    throw fallbackError('Netlify fonksiyonu yanıt vermedi (' + res.status + ')');
  }
  if (!res.ok) throw new Error((data && data.error) || ('Sunucu hatası: ' + res.status));
  return data;
}

async function call(route, body) {
  const spec = ROUTES[routeOf(route, body)];
  try {
    return await request(FN_BASE + spec.fn + (spec.query || ''), body);
  } catch (e) {
    if (!e.fallback) throw e;
    if (!WORKER_URL) throw new Error('Sunucu yok. Netlify fonksiyonu çalışmıyor.');
    return request(WORKER_URL + spec.worker, body);
  }
}
window.call = call;'''

CALL_RE = re.compile(
    r"async function call\(path, body\) \{.*?\nfunction serverMissing\(box\) \{.*?\n\}",
    re.S,
)

SITES = [
    ("await call('/start', { kind: 'clip'", "await call('clip', { kind: 'clip'"),
    ("await call('/start', { kind: 'video'", "await call('video', { kind: 'video'"),
    ("await call('/start', { kind: 'watch'", "await call('watch', { kind: 'watch'"),
    ("await call('/status')", "await call('status')"),
]


def patch(site: Path) -> None:
    index = site / "index.html"
    page = index.read_text(encoding="utf-8")
    if "FN_BASE" in page:
        print("panel: Netlify yolları zaten var")
        return
    page, count = CALL_RE.subn(NEW, page, count=1)
    if count != 1:
        raise SystemExit("panel: call() bloğu bulunamadı")
    for old, new in SITES:
        if old in page:
            page = page.replace(old, new)
    page = page.replace("  if (serverMissing(box)) return;\n", "")
    index.write_text(page, encoding="utf-8")
    print("panel: düğmeler /.netlify/functions yollarını kullanır")


def main() -> int:
    site = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "site"
    patch(site)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
