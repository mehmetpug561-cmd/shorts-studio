#!/usr/bin/env python3
"""Yayın adımı.

Verilen klasördeki videoyu veya klipleri site klasörüne (gh-pages) kopyalar,
eski büyük klasörleri temizler ve index.html dosyasını yeniden üretir.

Kullanım:
    python3 publish.py --site site --kind video --source videos/<slug>
    python3 publish.py --site site --kind clip  --source output/<slug>
"""
from __future__ import annotations

import argparse
import html
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAX_VIDEOS = 30  # gh-pages üzerinde tutulan en yeni video sayısı
MAX_CLIP_RUNS = 5  # gh-pages üzerinde tutulan en yeni klip çalışması sayısı

MONTHS = [
    "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
    "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Videoyu veya klipleri yayına yazar.")
    parser.add_argument("--site", type=Path, required=True, help="Site (gh-pages) klasörü.")
    parser.add_argument("--kind", choices=["video", "clip"], required=True, help="İçerik türü.")
    parser.add_argument("--source", type=Path, required=True, help="Kaynak klasör.")
    parser.add_argument("--date", help="Tarih (YYYY-MM-DD). Boşsa bugün (UTC).")
    return parser.parse_args()


def human_date(stamp: str) -> str:
    try:
        day = datetime.strptime(stamp, "%Y-%m-%d")
    except ValueError:
        return stamp
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def copy_files(source: Path, target: Path, patterns: list[str]) -> list[Path]:
    target.mkdir(parents=True, exist_ok=True)
    copied: list[Path] = []
    for pattern in patterns:
        for item in sorted(source.glob(pattern)):
            if item.is_file() and item.stat().st_size > 0:
                shutil.copy2(item, target / item.name)
                copied.append(target / item.name)
    return copied


def prune_videos(site: Path, keep: str) -> None:
    """Yeni klasör her zaman kalır; yalnız eskiler silinir."""
    root = site / "videos"
    if not root.is_dir():
        return
    folders = [p for p in root.iterdir() if p.is_dir() and p.name != keep]
    folders.sort(key=lambda p: p.name, reverse=True)
    for old in folders[max(0, MAX_VIDEOS - 1):]:
        shutil.rmtree(old, ignore_errors=True)


def prune_clips(site: Path, keep: str) -> None:
    """Yeni klasör her zaman kalır; yalnız eskiler silinir."""
    root = site / "klipler"
    if not root.is_dir():
        return
    folders = [p for p in root.iterdir() if p.is_dir() and p.name != keep]
    folders.sort(key=lambda p: p.name, reverse=True)
    for old in folders[max(0, MAX_CLIP_RUNS - 1):]:
        shutil.rmtree(old, ignore_errors=True)


def video_entries(site: Path) -> list[dict]:
    root = site / "videos"
    if not root.is_dir():
        return []
    entries = []
    for folder in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True):
        meta = read_json(folder / "metadata.json")
        video = folder / "video.mp4"
        if not video.is_file():
            continue
        stamp = folder.name[:10]
        entries.append(
            {
                "folder": folder.name,
                "date_label": human_date(stamp),
                "title": meta.get("title") or meta.get("topic") or folder.name[11:],
                "duration": meta.get("duration_seconds"),
                "video": f"videos/{folder.name}/{video.name}",
                "script": f"videos/{folder.name}/script.txt"
                if (folder / "script.txt").is_file()
                else "",
                "size_mb": round(video.stat().st_size / (1024 * 1024), 1),
                "quality_pass": meta.get("quality_pass", True),
                "quality_notes": meta.get("quality_notes", []),
            }
        )
    return entries


def clip_entries(site: Path) -> list[dict]:
    root = site / "klipler"
    if not root.is_dir():
        return []
    runs = []
    for folder in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True):
        info = read_json(folder / "info.json")
        clips = []
        for clip in info.get("clips", []):
            name = clip.get("file", "")
            if not name or not (folder / name).is_file():
                continue
            frame = clip.get("frame") or ""
            check = clip.get("check") or {}
            clips.append(
                {
                    "file": f"klipler/{folder.name}/{name}",
                    "duration": clip.get("duration"),
                    "size_mb": clip.get("size_mb"),
                    "hook": clip.get("hook") or "",
                    "poster": f"klipler/{folder.name}/{frame}" if frame and (folder / frame).is_file() else "",
                    "check_notes": check.get("notes") or [],
                }
            )
        if clips:
            runs.append(
                {
                    "folder": folder.name,
                    "date_label": human_date(folder.name[:10]),
                    "source": info.get("source_url", ""),
                    "note": info.get("whisper_note", ""),
                    "clips": clips,
                }
            )
    return runs


def video_cards(entries: list[dict]) -> str:
    cards = []
    for item in entries:
        duration = f"{float(item['duration']):.0f} sn" if item["duration"] else ""
        script_link = (
            f'<a class="link" href="{html.escape(item["script"])}" download>Senaryo</a>'
            if item["script"]
            else ""
        )
        quality_html = ""
        if not item.get("quality_pass", True):
            notes = ", ".join(item.get("quality_notes", []))
            quality_html = f'<p class="meta" style="color:var(--warn)">Kalite kapısı geçmedi: {html.escape(notes)}</p>'
        cards.append(
            f"""
      <article class="card">
        <video src="{html.escape(item['video'])}" controls playsinline preload="metadata"></video>
        <div class="body">
          <h3>{html.escape(item['title'])}</h3>
          <p class="meta">{html.escape(item['date_label'])} · {duration} · {item['size_mb']} MB</p>
          {quality_html}
          <div class="links">
            <a class="button" href="{html.escape(item['video'])}" download>Videoyu indir</a>
            {script_link}
          </div>
        </div>
      </article>"""
        )
    return "".join(cards)


def clip_cards(runs: list[dict]) -> str:
    blocks = []
    for run in runs:
        note = run.get("note", "")
        note_html = ""
        if note and ("yok" in note.lower() or "çalışmadı" in note.lower()):
            note_html = f'<p class="meta" style="color:var(--warn)">Altyazı: {html.escape(note)}</p>'
        elif note:
            note_html = f'<p class="meta">{html.escape(note)}</p>'
        for index, clip in enumerate(run["clips"], start=1):
            poster = f' poster="{html.escape(clip["poster"])}"' if clip.get("poster") else ""
            hook_html = (
                f'<p class="meta">Kanca: {html.escape(clip["hook"])}</p>'
                if clip.get("hook") else ""
            )
            check_html = ""
            if clip.get("check_notes"):
                check_html = (
                    '<p class="meta" style="color:var(--warn)">Kontrol: '
                    + html.escape(", ".join(clip["check_notes"])) + "</p>"
                )
            blocks.append(
                f"""
      <article class="card">
        <video src="{html.escape(clip['file'])}"{poster} controls playsinline preload="metadata"></video>
        <div class="body">
          <h3>Klip {index:02d}</h3>
          <p class="meta">{float(clip['duration'] or 0):.1f} sn · {clip['size_mb']} MB · {html.escape(run['date_label'])}</p>
          {hook_html}
          {check_html}
          <div class="links">
            <a class="button" href="{html.escape(clip['file'])}" download>Klibi indir</a>
          </div>
          {note_html}
        </div>
      </article>"""
            )
    return "".join(blocks)


CSS = """
  :root { color-scheme: dark; --bg:#0b0d12; --card:#141822; --line:#232936; --text:#e7e9ee;
          --muted:#9aa3b2; --accent:#3b82f6; --ok:#22c55e; --warn:#f59e0b; --err:#ef4444; }
  * { box-sizing: border-box; }
  body { margin: 0; padding: 20px 14px 56px; background: var(--bg); color: var(--text);
         font: 16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
  .wrap { max-width: 560px; margin: 0 auto; }
  h1 { margin: 0 0 4px; font-size: 1.5rem; letter-spacing: -0.02em; }
  .sub { margin: 0 0 18px; color: var(--muted); font-size: 0.92rem; }
  nav { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 4px; margin-bottom: 16px;
        border-bottom: 1px solid var(--line); }
  .tab { flex: 0 0 auto; padding: 9px 13px; border: 0; border-radius: 10px 10px 0 0;
         background: transparent; color: var(--muted); font: inherit; font-size: 0.9rem;
         font-weight: 600; cursor: pointer; }
  .tab.active { background: var(--card); color: var(--text); border-bottom: 2px solid var(--accent); }
  .card { background: var(--card); border: 1px solid var(--line); border-radius: 16px;
          overflow: hidden; margin-bottom: 18px; }
  video { display: block; width: 100%; max-height: 68vh; background: #000;
          aspect-ratio: 9 / 16; object-fit: contain; }
  .body { padding: 13px 15px 15px; }
  h2 { margin: 0 0 10px; font-size: 1.1rem; }
  h3 { margin: 0 0 5px; font-size: 1rem; line-height: 1.35; }
  .meta { margin: 0 0 11px; color: var(--muted); font-size: 0.84rem; }
  .links { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
  .button { display: inline-block; padding: 10px 16px; border-radius: 10px; background: var(--accent);
            color: #fff; text-decoration: none; font-weight: 600; font-size: 0.92rem; border: 0; }
  .button:active { background: #2563eb; }
  .button[disabled] { opacity: 0.55; }
  .link { color: #9ec5ff; text-decoration: none; font-size: 0.9rem; }
  label { display: block; font-size: 0.85rem; color: var(--muted); margin: 14px 0 6px; }
  input[type=text], input[type=number] { width: 100%; padding: 12px 13px; border-radius: 10px;
      border: 1px solid var(--line); background: #0f131c; color: var(--text); font: inherit; }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
  .chip { padding: 9px 14px; border-radius: 999px; border: 1px solid var(--line);
          background: #0f131c; color: var(--text); font: inherit; font-size: 0.88rem; cursor: pointer; }
  .chip.active { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
  .row { display: none; gap: 10px; margin-top: 10px; }
  .row.show { display: flex; }
  .row input { width: 50%; }
  .note { margin-top: 14px; padding: 11px 13px; border-radius: 10px; font-size: 0.9rem;
          background: #0f131c; border: 1px solid var(--line); color: var(--muted); }
  .note.ok { border-color: var(--ok); color: #bbf7d0; }
  .note.warn { border-color: var(--warn); color: #fde68a; }
  .note.err { border-color: var(--err); color: #fecaca; }
  .hint { color: var(--muted); font-size: 0.85rem; margin: 6px 0 14px; }
  footer { color: #6b7484; font-size: 0.78rem; margin-top: 26px; text-align: center; }
"""

JS = """
const P = window.PANEL || { worker: "", videos: [], clips: [] };
const $ = (sel, root) => (root || document).querySelector(sel);
const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

function setTab(id) {
  $$('.tab').forEach((btn) => btn.classList.toggle('active', btn.dataset.tab === id));
  $$('.panel').forEach((panel) => { panel.hidden = panel.id !== id; });
  if (history.replaceState) history.replaceState(null, '', '#' + id);
}
$$('.tab').forEach((btn) => btn.addEventListener('click', () => setTab(btn.dataset.tab)));
const initial = (location.hash || '').replace('#', '');
if (initial && $('#' + initial)) setTab(initial);

function note(box, text, kind) {
  box.className = 'note' + (kind ? ' ' + kind : '');
  box.textContent = text;
}

const clipState = { count: 4, mode: '10-60', min: 10, max: 60 };
const faceState = { value: 'kapali', size: 0.4 };

$$('#clip-count .chip').forEach((chip) => chip.addEventListener('click', () => {
  $$('#clip-count .chip').forEach((c) => c.classList.toggle('active', c === chip));
  clipState.count = Number(chip.dataset.value);
}));

function applyPreset(mode) {
  clipState.mode = mode;
  $$('#clip-length .chip').forEach((c) => c.classList.toggle('active', c.dataset.value === mode));
  const custom = $('#custom-range');
  if (mode === 'free') {
    custom.classList.add('show');
    clipState.min = Number($('#min').value || 10);
    clipState.max = Number($('#max').value || 60);
  } else {
    custom.classList.remove('show');
    const parts = mode.split('-');
    clipState.min = Number(parts[0]);
    clipState.max = Number(parts[1]);
  }
}
$$('#clip-length .chip').forEach((chip) => chip.addEventListener('click', () => applyPreset(chip.dataset.value)));
['min', 'max'].forEach((id) => $('#' + id).addEventListener('input', () => {
  if (clipState.mode !== 'free') return;
  clipState.min = Number($('#min').value || 0);
  clipState.max = Number($('#max').value || 0);
}));
applyPreset('10-60');
$$('#face-region .chip').forEach((chip) => chip.addEventListener('click', () => {
  $$('#face-region .chip').forEach((c) => c.classList.toggle('active', c === chip));
  faceState.value = chip.dataset.value;
}));
$$('#face-size .chip').forEach((chip) => chip.addEventListener('click', () => {
  $$('#face-size .chip').forEach((c) => c.classList.toggle('active', c === chip));
  faceState.size = Number(chip.dataset.value);
}));

const EXAMPLE_URL = 'https://media.w3.org/2010/05/sintel/trailer.mp4';
$('#clip-example').addEventListener('click', () => {
  $('#clip-url').value = EXAMPLE_URL;
  note($('#clip-note'), 'Örnek link yazıldı. Tamam düğmesine bas.', 'ok');
});

async function call(path, body) {
  const res = await fetch(P.worker.replace(/\\/$/, '') + path, {
    method: body ? 'POST' : 'GET',
    headers: body ? { 'content-type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  let data = {};
  try { data = await res.json(); } catch (e) { data = {}; }
  if (!res.ok) throw new Error(data.error || ('Sunucu hatası: ' + res.status));
  return data;
}

function serverMissing(box) {
  if (P.worker) return false;
  note(box, 'Sunucu bağlı değil. Panel şu an sadece yayınlanan içerikleri gösterir. Sunucu adresi config.json içindeki api.worker_url alanında.', 'warn');
  return true;
}

const STATE_TR = { queued: 'Sırada', in_progress: 'Çalışıyor', completed: 'Bitti',
  request: 'İstendi', waiting: 'Bekliyor', pending: 'Bekliyor' };
const RESULT_TR = { success: 'başarılı', failure: 'başarısız', cancelled: 'iptal', skipped: 'atlandı' };

function runText(run) {
  if (!run) return 'Çalışma bulunamadı.';
  const state = STATE_TR[run.status] || run.status;
  if (run.conclusion) return state + ' · ' + (RESULT_TR[run.conclusion] || run.conclusion);
  return state;
}

function sleep(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }

async function poll(box, kind, onDone) {
  for (let i = 0; i < 120; i += 1) {
    let data;
    try { data = await call('/status'); } catch (e) { note(box, 'Durum alınamadı: ' + e.message, 'err'); return; }
    const run = kind === 'watch' ? data.watch_run : (kind === 'video' ? data.video_run : data.clips_run);
    note(box, 'Durum: ' + runText(run), '');
    if (run && run.conclusion) {
      if (run.conclusion === 'success') {
        note(box, 'Bitti. Sonuç yayında.', 'ok');
        if (onDone) onDone(run);
      } else {
        note(box, 'Çalışma ' + (RESULT_TR[run.conclusion] || run.conclusion) + '. GitHub kaydı: ' + (run.url || ''), 'err');
      }
      return;
    }
    await sleep(8000);
  }
  note(box, 'Zaman aşımı. Sayfayı yenileyip tekrar bakın.', 'warn');
}

function showClips(run) {
  const box = $('#clip-result');
  if (!run || !run.url) { box.innerHTML = ''; return; }
  box.innerHTML = '<p class="hint">Klipler birkaç saniye içinde aşağıdaki listede görünür. Kayıt: <a class="link" href="' +
    run.url + '" target="_blank" rel="noopener">GitHub</a></p>';
}

$('#clip-start').addEventListener('click', async () => {
  const box = $('#clip-note');
  const url = $('#clip-url').value.trim();
  if (!/^https?:\\/\\/\\S+$/i.test(url)) { note(box, 'Video linki geçersiz. http ile başlayan bir link yazın.', 'warn'); return; }
  if (serverMissing(box)) return;
  const min = Number(clipState.min);
  const max = Number(clipState.max);
  if (!(min >= 0 && max > min && max <= 600)) { note(box, 'Süre aralığı geçersiz. Alt sınır üst sınırdan küçük olmalı.', 'warn'); return; }
  const button = $('#clip-start');
  button.disabled = true;
  note(box, 'Gönderiliyor...', '');
  try {
    const hook = ($('#clip-hook').value || '').trim();
    await call('/start', { kind: 'clip', url, count: clipState.count, start: min, end: max, face: faceState.value, face_size: faceState.size, hook });
    note(box, 'İş başladı. Klip sayısı ' + clipState.count + ', süre ' + min + '-' + max + ' sn.', 'ok');
    const prog = $('#clip-progress');
    const bar = $('#clip-progress-bar');
    const txt = $('#clip-progress-text');
    prog.hidden = false;
    bar.style.width = '0%';
    txt.textContent = 'Hazırlanıyor...';
    for (let i = 0; i < 360; i += 1) {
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
    }
    showClips(null);
  } catch (e) {
    note(box, 'Başlatılamadı: ' + e.message, 'err');
  } finally {
    button.disabled = false;
  }
});

$('#video-start').addEventListener('click', async () => {
  const box = $('#video-note');
  if (serverMissing(box)) return;
  const button = $('#video-start');
  button.disabled = true;
  note(box, 'Gönderiliyor...', '');
  try {
    await call('/start', { kind: 'video', topic: $('#video-topic').value.trim() });
    note(box, 'İş başladı. Video yaklaşık 2 dakikada hazır olur.', 'ok');
    await poll(box, 'video');
  } catch (e) {
    note(box, 'Başlatılamadı: ' + e.message, 'err');
  } finally {
    button.disabled = false;
  }
});

$('#watch-start').addEventListener('click', async () => {
  const box = $('#watch-note');
  if (serverMissing(box)) return;
  const button = $('#watch-start');
  button.disabled = true;
  note(box, 'Gönderiliyor...', '');
  try {
    await call('/start', { kind: 'watch' });
    note(box, 'Kanal kontrolü başladı.', 'ok');
    await poll(box, 'watch');
  } catch (e) {
    note(box, 'Başlatılamadı: ' + e.message, 'err');
  } finally {
    button.disabled = false;
  }
});
"""

TEMPLATE = """<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark">
<title>Shorts Studio</title>
<style>__CSS__</style>
</head>
<body>
<div class="wrap">
  <h1>Shorts Studio</h1>
  <p class="sub">Video üret, klip kes, kanalı izle. Hepsi tek sayfada.</p>

  <nav>
    <button class="tab active" data-tab="video">Video üret</button>
    <button class="tab" data-tab="clip">Klip kes</button>
    <button class="tab" data-tab="watch">Kanal izle</button>
    <button class="tab" data-tab="videos">Videolar</button>
  </nav>

  <section class="panel" id="video">
    <div class="card"><div class="body">
      <h2>Video üret</h2>
      <p class="hint">Konu boş kalırsa sıradaki konu seçilir. Video yaklaşık 2 dakikada hazır olur.</p>
      <label for="video-topic">Konu (isteğe bağlı)</label>
      <input id="video-topic" type="text" placeholder="Örnek: Bermuda Şeytan Üçgeni">
      <div class="links" style="margin-top:14px">
        <button class="button" id="video-start">Tamam</button>
      </div>
      <div class="note" id="video-note">__SERVER_NOTE__</div>
    </div></div>
  </section>

  <section class="panel" id="clip" hidden>
    <div class="card"><div class="body">
      <h2>Klip kes</h2>
      <label for="clip-url">Video linki</label>
      <input id="clip-url" type="text" placeholder="https://ornek.com/video.mp4" inputmode="url">
      <p class="hint">Doğrudan video dosyası veya YouTube linki yapıştır.</p>
      <label for="clip-hook">Kanca yazısı (isteğe bağlı)</label>
      <input id="clip-hook" type="text" maxlength="60" placeholder="Boş kalırsa klibin ilk cümlesinden üretilir">
      <p class="hint">Çalışan örnek: https://media.w3.org/2010/05/sintel/trailer.mp4</p>
      <div class="chips">
        <button class="chip" id="clip-example" type="button">Örnek linki yaz</button>
      </div>
      <label>Klip sayısı</label>
      <div class="chips" id="clip-count">
        <button class="chip" data-value="1">1</button>
        <button class="chip" data-value="2">2</button>
        <button class="chip active" data-value="4">4</button>
        <button class="chip" data-value="6">6</button>
        <button class="chip" data-value="10">10</button>
        <button class="chip" data-value="25">25</button>
      </div>
      <label>Klip süresi</label>
      <div class="chips" id="clip-length">
        <button class="chip" data-value="0-20">0-20 sn</button>
        <button class="chip" data-value="10-30">10-30 sn</button>
        <button class="chip" data-value="20-45">20-45 sn</button>
        <button class="chip active" data-value="10-60">10-60 sn</button>
        <button class="chip" data-value="30-90">30-90 sn</button>
        <button class="chip" data-value="free">Serbest</button>
      </div>
      <div class="row" id="custom-range">
        <input id="min" type="number" min="0" max="590" value="10" inputmode="numeric" placeholder="Alt sn">
        <input id="max" type="number" min="1" max="600" value="60" inputmode="numeric" placeholder="Üst sn">
      </div>
      <label>Yüz kamerası</label>
      <div class="chips" id="face-region">
        <button class="chip" data-value="sol-ust">Sol üst</button>
        <button class="chip" data-value="sol-alt">Sol alt</button>
        <button class="chip" data-value="sag-ust">Sağ üst</button>
        <button class="chip" data-value="sag-alt">Sağ alt</button>
        <button class="chip active" data-value="kapali">Kapalı</button>
      </div>
      <label>Yüz kamerası boyutu</label>
      <div class="chips" id="face-size">
        <button class="chip" data-value="0.35">%35</button>
        <button class="chip active" data-value="0.4">%40</button>
        <button class="chip" data-value="0.5">%50</button>
      </div>
      <div class="links" style="margin-top:16px">
        <button class="button" id="clip-start">Tamam</button>
      </div>
      <div class="note" id="clip-note">__SERVER_NOTE__</div>
      <div id="clip-progress" hidden>
        <div class="hint" id="clip-progress-text">Hazırlanıyor...</div>
        <div style="height:8px;background:#0f131c;border-radius:8px;overflow:hidden;margin:8px 0 4px">
          <div id="clip-progress-bar" style="height:100%;width:0%;background:var(--accent);transition:width .4s"></div>
        </div>
      </div>
      <div id="clip-result"></div>
    </div></div>
    <h2>Yayındaki klipler</h2>
    <p class="hint">Son 5 klip çalışması yayında kalır.</p>
    __CLIPS__
  </section>

  <section class="panel" id="watch" hidden>
    <div class="card"><div class="body">
      <h2>Kanal izle</h2>
      <p class="hint">Kanal saatte bir kontrol edilir. Yeni video bulunursa klip kesme işi kendiliğinden başlar.</p>
      <p class="meta">__WATCH_INFO__</p>
      <div class="links">
        <button class="button" id="watch-start">Şimdi kontrol et</button>
      </div>
      <div class="note" id="watch-note">__SERVER_NOTE__</div>
    </div></div>
  </section>

  <section class="panel" id="videos" hidden>
    <h2>Videolar</h2>
    <p class="hint">En yeni video en üstte. Toplam __COUNT__ video.</p>
    __VIDEOS__
  </section>

  <footer>GitHub Pages üzerinde yayınlanır. Videolar her gün otomatik üretilir.</footer>
</div>
<script>window.PANEL = __DATA__;</script>
<script>__JS__</script>
</body>
</html>
"""


def build_index(site: Path) -> str:
    config = read_json(ROOT / "config.json")
    state = read_json(ROOT / "state.json")
    worker = str((config.get("api") or {}).get("worker_url", "") or "").strip()
    watch = config.get("watch") or {}
    videos = video_entries(site)
    runs = clip_entries(site)

    if watch.get("enabled"):
        watch_info = "Kanal izleme açık. Yeni video bulununca klip kesme işi başlar."
    else:
        watch_info = "Kanal izleme kapalı."
    channel = str(watch.get("channel_id", "") or "").strip()
    if channel:
        watch_info += f" Kanal: {channel}."
    if state.get("last_title"):
        watch_info += f" Son işlenen video: {state['last_title']}."

    data = {
        "worker": worker,
        "watch": {"enabled": bool(watch.get("enabled")), "channel_id": channel},
        "videos": [v["video"] for v in videos],
        "clips": [c["file"] for r in runs for c in r["clips"]],
    }
    page = TEMPLATE.replace("__CSS__", CSS).replace("__JS__", JS)
    page = page.replace("__DATA__", json.dumps(data, ensure_ascii=False))
    page = page.replace("__COUNT__", str(len(videos)))
    page = page.replace("__WATCH_INFO__", html.escape(watch_info))
    page = page.replace("__VIDEOS__", video_cards(videos))
    page = page.replace("__CLIPS__", clip_cards(runs))
    page = page.replace(
        "__SERVER_NOTE__",
        "Hazır." if worker else "Sunucu bağlı değil. Sunucu adresi config.json içinde yok.",
    )
    return page


def main() -> int:
    args = parse_args()
    source = args.source
    if not source.is_dir():
        print(f"HATA: kaynak klasör yok: {source}")
        return 1

    stamp = args.date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    slug = source.name
    site = args.site
    site.mkdir(parents=True, exist_ok=True)
    (site / ".nojekyll").write_text("", encoding="utf-8")

    if args.kind == "video":
        if not (source / "video.mp4").is_file():
            print(f"HATA: video.mp4 yok: {source}")
            return 1
        target = site / "videos" / f"{stamp}-{slug}"
        copied = copy_files(source, target, ["video.mp4", "script.txt", "metadata.json"])
        prune_videos(site, target.name)
    else:
        target = site / "klipler" / f"{stamp}-{slug}"
        # Aynı gün aynı video yeniden işlenirse eski çalışma silinmesin: yeni klasör aç.
        suffix = 2
        base_target = target
        while target.exists():
            target = base_target.with_name(f"{base_target.name}-{suffix}")
            suffix += 1
        copied = copy_files(source, target, ["*.mp4", "*.txt", "*.jpg", "info.json"])
        if not any(p.suffix == ".mp4" for p in copied):
            print(f"HATA: klip mp4 yok: {source}")
            return 1
        prune_clips(site, target.name)

    (site / "index.html").write_text(build_index(site), encoding="utf-8")
    size = sum(p.stat().st_size for p in copied) / (1024 * 1024)
    print(f"Yayına yazıldı: {target.relative_to(site)} ({len(copied)} dosya, {size:.1f} MB)")
    print(f"index.html güncellendi: {site / 'index.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
