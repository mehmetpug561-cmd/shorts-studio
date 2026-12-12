#!/usr/bin/env python3
"""Shorts üretim hattı için basit web arayüzü.

Telefondan açılır: konu yaz, "Video üret" düğmesine bas, videoyu izle veya indir.
Aynı anda tek iş çalışır; ikinci istek reddedilmez, kuyruğa girer (worker ile aynı).

Çalıştırma:
    python3 web/server.py            # http://0.0.0.0:8000
"""
from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline import config  # noqa: E402
from klip import config as klip_config  # noqa: E402
from klip.jobs import KlipManager  # noqa: E402

PORT = int(os.environ.get("PORT", "8000"))
STAGES = {
    1: "Seslendirme yapılıyor (edge-tts)...",
    2: "Altyazılar hazırlanıyor...",
    3: "Arka plan görselleri üretiliyor...",
    4: "Sahneler ve zoom hazırlanıyor...",
    5: "Müzik ekleniyor...",
    6: "Video birleştiriliyor ve altyazı yakılıyor...",
}


class Job:
    def __init__(self, topic: str) -> None:
        self.id = uuid.uuid4().hex[:10]
        self.topic = topic
        self.status = "queued"
        self.stage = 0
        self.message = "Sırada. Birazdan başlayacak."
        self.created = time.time()
        self.finished: float | None = None
        self.slug: str | None = None
        self.duration: float | None = None
        self.size_mb: float | None = None
        self.title: str | None = None
        self.error: str | None = None
        self.log: list[str] = []

    def to_dict(self) -> dict:
        data = {
            "id": self.id,
            "topic": self.topic,
            "status": self.status,
            "stage": self.stage,
            "message": self.message,
            "elapsed": round((self.finished or time.time()) - self.created, 1),
            "slug": self.slug,
            "duration": self.duration,
            "size_mb": self.size_mb,
            "title": self.title,
            "error": self.error,
        }
        if self.status == "done" and self.slug:
            data["video_url"] = f"/video/{self.slug}.mp4"
            data["download_url"] = f"/download/{self.slug}.mp4"
        return data


class Manager:
    """Tek işçi iş parçacığı; istekler kuyrukta bekler, reddedilmez."""

    def __init__(self) -> None:
        self.jobs: dict[str, Job] = {}
        self.order: list[str] = []
        self.lock = threading.Lock()
        self.queue: queue.Queue[Job] = queue.Queue()  # sınırsız: ikinci istek bekler
        self.worker = threading.Thread(target=self._loop, daemon=True)
        self.worker.start()

    def busy(self) -> bool:
        with self.lock:
            for job in self.jobs.values():
                if job.status in ("queued", "running"):
                    return True
        return False

    def waiting(self) -> int:
        with self.lock:
            return sum(1 for job in self.jobs.values() if job.status == "queued")

    def submit(self, topic: str) -> Job:
        job = Job(topic)
        ahead = self.waiting()
        if ahead:
            job.message = f"Sırada ({ahead + 1}. sırada)."
        self.queue.put(job)
        with self.lock:
            self.jobs[job.id] = job
            self.order.append(job.id)
            if len(self.order) > 20:
                old = self.order.pop(0)
                self.jobs.pop(old, None)
        return job

    def get(self, job_id: str) -> Job | None:
        with self.lock:
            return self.jobs.get(job_id)

    def update(self, job: Job, **fields) -> None:
        with self.lock:
            for key, value in fields.items():
                setattr(job, key, value)

    def _loop(self) -> None:
        while True:
            job = self.queue.get()
            try:
                self._run(job)
            except Exception as error:  # noqa: BLE001
                self.update(job, status="error", error=str(error),
                            message="Üretim başarısız.", finished=time.time())
            finally:
                self.queue.task_done()

    def _run(self, job: Job) -> None:
        self.update(job, status="running", message="Üretim başladı.", finished=None)
        cmd = [sys.executable, str(ROOT / "make_video.py")]
        if job.topic:
            cmd += ["--topic", job.topic]
        env = dict(os.environ, PYTHONUNBUFFERED="1")
        proc = subprocess.Popen(
            cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, env=env,
        )
        video_path: Path | None = None
        stage_seen = 0
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.rstrip()
            job.log.append(line)
            match = re.match(r"^\[(\d)/6\]", line)
            if match:
                stage_seen = int(match.group(1))
                self.update(job, stage=stage_seen, message=STAGES.get(stage_seen, "Çalışıyor..."))
            elif line.startswith("Bitti: "):
                video_path = Path(line[len("Bitti: "):].strip())
            elif line.startswith("HATA:"):
                job.error = line
        code = proc.wait()
        if code != 0 or video_path is None or not video_path.is_file():
            self.update(
                job, status="error", finished=time.time(),
                message="Üretim başarısız oldu.",
                error=job.error or ("Çıkış kodu " + str(code)),
            )
            return
        slug = video_path.parent.name
        title = job.topic or slug
        duration = None
        meta_file = video_path.parent / "metadata.json"
        if meta_file.is_file():
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                title = meta.get("title", title)
                duration = meta.get("duration_seconds")
            except Exception:  # noqa: BLE001
                pass
        self.update(
            job, status="done", stage=6, finished=time.time(), slug=slug,
            title=title, duration=duration,
            size_mb=round(video_path.stat().st_size / (1024 * 1024), 1),
            message="Video hazır.",
        )


MANAGER = Manager()
KLIP = KlipManager()


PAGE = """<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Shorts Üretici</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body { margin: 0; padding: 20px 16px 48px; font-family: system-ui, -apple-system, sans-serif;
         background: #0d1117; color: #f2f4f8; }
  h1 { font-size: 22px; margin: 0 0 6px; }
  p.sub { color: #9aa4b2; font-size: 14px; margin: 0 0 20px; }
  label { display: block; font-size: 14px; margin: 0 0 8px; color: #c7cfda; }
  input { width: 100%; padding: 14px; font-size: 16px; border-radius: 12px;
          border: 1px solid #2a3240; background: #161b22; color: #f2f4f8; }
  button { width: 100%; padding: 16px; margin-top: 12px; font-size: 17px; font-weight: 700;
           border: 0; border-radius: 12px; background: #ff2d55; color: #fff; }
  button:disabled { background: #3a2029; color: #8a8f9a; }
  .card { margin-top: 20px; padding: 16px; border-radius: 14px; background: #161b22;
          border: 1px solid #232a36; }
  .status { font-size: 15px; }
  .status strong { display: block; font-size: 17px; margin-bottom: 6px; }
  .muted { color: #9aa4b2; font-size: 13px; }
  .bar { height: 6px; border-radius: 6px; background: #232a36; overflow: hidden; margin-top: 12px; }
  .bar > div { height: 100%; width: 0; background: #ff2d55; transition: width .4s; }
  video { width: 100%; border-radius: 14px; margin-top: 12px; background: #000; }
  a.dl { display: block; text-align: center; margin-top: 12px; padding: 14px;
         border-radius: 12px; background: #1f6feb; color: #fff; text-decoration: none;
         font-weight: 700; }
  .err { color: #ff7b72; }
  .hidden { display: none; }
</style>
</head>
<body>
  <h1>Shorts Üretici</h1>
  <p class="sub">Türkçe dikey video. Üretim yaklaşık <strong>2 dakika</strong> sürer.
     Sayfayı açık tutun.</p>

  <label for="topic">Konu</label>
  <input id="topic" placeholder="Boş bırakırsan sıradaki konu seçilir" autocomplete="off">
  <button id="go">Video üret</button>

    <div class="card"><a class="dl" href="/klip" style="margin:0;background:#1f6feb">Klip Kesici →</a></div>

  <div class="card" id="statusCard">
    <div class="status" id="statusText"><strong>Hazır</strong>Konu yazıp düğmeye basın.</div>
    <div class="bar"><div id="bar"></div></div>
  </div>

  <div class="card hidden" id="resultCard">
    <div class="status" id="resultTitle"><strong>Video hazır</strong></div>
    <video id="player" controls playsinline preload="metadata"></video>
    <a class="dl" id="download" href="#">Videoyu indir (mp4)</a>
  </div>

<script>
let jobId = null;
let timer = null;
const go = document.getElementById('go');
const topic = document.getElementById('topic');
const statusText = document.getElementById('statusText');
const bar = document.getElementById('bar');
const resultCard = document.getElementById('resultCard');
const player = document.getElementById('player');
const download = document.getElementById('download');

function setStatus(title, detail, percent) {
  statusText.innerHTML = '<strong>' + title + '</strong>' + (detail || '');
  bar.style.width = (percent || 0) + '%';
}

async function poll() {
  try {
    const r = await fetch('/api/jobs/' + jobId, {cache: 'no-store'});
    const j = await r.json();
    if (j.status === 'queued') {
      setStatus('Sırada', (j.message || 'Birazdan başlayacak.') + ' (' + j.elapsed + ' sn)', 4);
    } else if (j.status === 'running') {
      setStatus(j.message, 'Geçen süre: ' + j.elapsed + ' sn', Math.max(8, (j.stage || 0) / 6 * 100));
    } else if (j.status === 'done') {
      clearInterval(timer);
      setStatus('Video hazır', 'Süre: ' + j.duration + ' sn · Boyut: ' + j.size_mb + ' MB · Toplam: ' + j.elapsed + ' sn', 100);
      resultCard.classList.remove('hidden');
      document.getElementById('resultTitle').innerHTML = '<strong>' + (j.title || 'Video hazır') + '</strong>' + (j.topic || '');
      player.src = j.video_url;
      download.href = j.download_url;
      go.disabled = false;
    } else if (j.status === 'error') {
      clearInterval(timer);
      setStatus('Hata', (j.error || 'Üretim başarısız.') + '', 100);
      go.disabled = false;
    }
  } catch (e) {
    setStatus('Bağlantı hatası', 'Tekrar denenecek...', 0);
  }
}

go.addEventListener('click', async () => {
  go.disabled = true;
  resultCard.classList.add('hidden');
  setStatus('İstek gönderiliyor', '...', 2);
  try {
    const r = await fetch('/api/jobs', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({topic: topic.value.trim()})
    });
    const j = await r.json();
    if (!r.ok) {
      setStatus('İstek kabul edilmedi', j.error || 'Tekrar deneyin.', 0);
      go.disabled = false;
      return;
    }
    jobId = j.id;
    setStatus('Sıraya alındı', j.message || '', 4);
    if (timer) clearInterval(timer);
    timer = setInterval(poll, 2000);
    poll();
  } catch (e) {
    setStatus('Hata', 'Sunucuya ulaşılamadı.', 0);
    go.disabled = false;
  }
});
</script>
</body>
</html>
"""


KLIP_PAGE = """<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Klip Kesici</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body { margin: 0; padding: 18px 14px 56px; font-family: system-ui, -apple-system, sans-serif;
         background: #0d1117; color: #f2f4f8; }
  h1 { font-size: 22px; margin: 0 0 4px; }
  .sub { color: #9aa4b2; font-size: 13px; margin: 0 0 18px; }
  .back { display: inline-block; margin-bottom: 14px; color: #7fb2ff; font-size: 14px;
          text-decoration: none; }
  label { display: block; font-size: 14px; color: #c7cfda; margin: 18px 0 8px; }
  input[type=text], input[type=number] { width: 100%; padding: 15px; font-size: 16px;
          border-radius: 12px; border: 1px solid #2a3240; background: #161b22; color: #f2f4f8; }
  .row { display: flex; flex-wrap: wrap; gap: 8px; }
  .chip { flex: 1 1 auto; min-width: 64px; padding: 14px 10px; text-align: center; font-size: 16px;
          border-radius: 12px; background: #161b22; border: 1px solid #2a3240; color: #cfd6e2;
          cursor: pointer; user-select: none; }
  .chip.on { background: #ff2d55; border-color: #ff2d55; color: #fff; font-weight: 700; }
  .free { display: none; gap: 8px; margin-top: 10px; }
  .free.on { display: flex; }
  .free input { flex: 1; }
  #go { width: 100%; padding: 20px; margin-top: 22px; font-size: 20px; font-weight: 800;
        border: 0; border-radius: 14px; background: #ff2d55; color: #fff; }
  #go:disabled { background: #3a2029; color: #8a8f9a; }
  .card { margin-top: 16px; padding: 16px; border-radius: 14px; background: #161b22;
          border: 1px solid #232a36; }
  .bar { height: 8px; border-radius: 8px; background: #232a36; overflow: hidden; margin: 12px 0; }
  .bar > div { height: 100%; width: 0; background: #ff2d55; transition: width .5s; }
  .steps { font-size: 13px; color: #9aa4b2; line-height: 1.7; }
  .steps .on { color: #fff; font-weight: 600; }
  .steps .ok { color: #6dd58c; }
  .clip { border-top: 1px solid #232a36; padding-top: 14px; margin-top: 14px; }
  .clip:first-child { border-top: 0; margin-top: 0; padding-top: 0; }
  video { width: 100%; max-height: 70vh; border-radius: 12px; background: #000; }
  .dl { display: block; text-align: center; margin-top: 10px; padding: 13px;
        border-radius: 12px; background: #1f6feb; color: #fff; text-decoration: none; font-weight: 700; }
  .meta { font-size: 12px; color: #9aa4b2; margin-top: 8px; line-height: 1.6; }
  .err { color: #ff7b72; white-space: pre-wrap; }
  .hidden { display: none; }
  .note { font-size: 12px; color: #8a93a1; margin-top: 18px; }
</style>
</head>
<body>
<a class="back" href="/">← Video üret</a>
<h1>Klip Kesici</h1>
<p class="sub">Video linkini yapıştır. Araç en çekici yerleri bulup dikey klip keser.
  İşlem birkaç dakika sürebilir. Sayfayı açık tut.</p>

<label for="url">Video linki</label>
<input id="url" type="text" inputmode="url" autocomplete="off" spellcheck="false"
       placeholder="https://...">

<label>Klip sayısı</label>
<div class="row" id="counts">
  <div class="chip" data-v="1">1</div>
  <div class="chip" data-v="2">2</div>
  <div class="chip on" data-v="4">4</div>
  <div class="chip" data-v="6">6</div>
  <div class="chip" data-v="10">10</div>
  <div class="chip" data-v="25">25</div>
</div>

<label>Klip uzunluğu</label>
<div class="row" id="lengths">
  <div class="chip" data-min="0" data-max="20">0-20 sn</div>
  <div class="chip" data-min="10" data-max="30">10-30 sn</div>
  <div class="chip" data-min="20" data-max="45">20-45 sn</div>
  <div class="chip on" data-min="10" data-max="60">10-60 sn</div>
  <div class="chip" data-min="30" data-max="90">30-90 sn</div>
  <div class="chip" data-min="free">serbest</div>
</div>
<div class="free" id="free">
  <input id="minS" type="number" min="1" max="300" value="10" placeholder="alt sn">
  <input id="maxS" type="number" min="2" max="600" value="60" placeholder="üst sn">
</div>

<label>Yüz kamerası</label>
<div class="row" id="faces">
  <div class="chip on" data-v="oto">oto</div>
  <div class="chip" data-v="sol-ust">sol-üst</div>
  <div class="chip" data-v="sol-alt">sol-alt</div>
  <div class="chip" data-v="sag-ust">sağ-üst</div>
  <div class="chip" data-v="sag-alt">sağ-alt</div>
  <div class="chip" data-v="kapali">kapalı</div>
</div>

<label for="hook">Kanca yazısı (boşsa ilk cümleden üretilir)</label>
<input id="hook" type="text" maxlength="60" autocomplete="off" placeholder="ör. BU KADAR MI?">

<button id="go">Tamam</button>

<div class="card hidden" id="progressCard">
  <div id="pmsg">Hazırlanıyor...</div>
  <div class="bar"><div id="pbar"></div></div>
  <div class="steps" id="steps"></div>
</div>

<div class="card hidden" id="resultCard">
  <div id="summary"></div>
  <a class="dl" id="zip" href="#">Tüm klipleri indir (zip)</a>
  <div id="clips"></div>
</div>

<p class="note">Sadece hakkına sahip olduğun videoları işle. İndirdiğin videoyu
  paylaşmadan önce kullanım iznini kontrol et.</p>

<script>
let count = 4;
let lengthValue = {min: 10, max: 60};
let face = 'oto';
let jobId = null;
let timer = null;
const STEPS = ['Video indiriliyor', 'Ses analiz ediliyor', 'Klipler kesiliyor', 'Altyazı basılıyor'];

function chipGroup(id, onPick) {
  const box = document.getElementById(id);
  box.addEventListener('click', (e) => {
    const chip = e.target.closest('.chip');
    if (!chip) return;
    box.querySelectorAll('.chip').forEach(c => c.classList.remove('on'));
    chip.classList.add('on');
    onPick(chip);
  });
}

chipGroup('counts', (chip) => { count = parseInt(chip.dataset.v, 10); });
chipGroup('faces', (chip) => { face = chip.dataset.v; });
chipGroup('lengths', (chip) => {
  const free = chip.dataset.min === 'free';
  document.getElementById('free').classList.toggle('on', free);
  if (free) {
    lengthValue = {min: parseFloat(document.getElementById('minS').value || '10'),
                   max: parseFloat(document.getElementById('maxS').value || '60')};
  } else {
    lengthValue = {min: parseFloat(chip.dataset.min), max: parseFloat(chip.dataset.max)};
  }
});

function readFree() {
  if (document.getElementById('free').classList.contains('on')) {
    lengthValue = {min: parseFloat(document.getElementById('minS').value || '10'),
                   max: parseFloat(document.getElementById('maxS').value || '60')};
  }
  return lengthValue;
}

function stepsHtml(percent, status) {
  const active = percent < 26 ? 0 : percent < 58 ? 1 : percent < 96 ? 2 : 3;
  return STEPS.map((name, i) => {
    const cls = status === 'done' || i < active ? 'ok' : i === active ? 'on' : '';
    const mark = cls === 'ok' ? '✓ ' : cls === 'on' ? '→ ' : '· ';
    return '<div class="' + cls + '">' + mark + name + '</div>';
  }).join('');
}

function renderResult(result) {
  document.getElementById('summary').innerHTML =
    '<strong>' + result.clip_count + ' klip hazır.</strong><div class="meta">' +
    'Kaynak süresi: ' + result.source_duration + ' sn · ' + result.whisper_note + '</div>';
  document.getElementById('zip').href = result.zip_url;
  const box = document.getElementById('clips');
  box.innerHTML = '';
  result.clips.forEach((clip) => {
    const div = document.createElement('div');
    div.className = 'clip';
    div.innerHTML =
      '<div><strong>' + clip.index + '. klip</strong> · ' + clip.start.toFixed(1) + '–' +
      clip.end.toFixed(1) + ' sn (' + clip.duration.toFixed(1) + ' sn)</div>' +
      '<video controls playsinline preload="metadata" src="' + clip.url + '"></video>' +
      '<a class="dl" href="' + clip.download_url + '">İndir (mp4)</a>' +
      '<div class="meta">Puan: ' + clip.score + ' · ' + clip.reasons.join(', ') +
      '<br>Kanca: ' + clip.hook + ' · ' + clip.size_mb + ' MB</div>';
    box.appendChild(div);
  });
  document.getElementById('resultCard').classList.remove('hidden');
}

async function poll() {
  try {
    const res = await fetch('/api/klip/jobs/' + jobId, {cache: 'no-store'});
    const job = await res.json();
    document.getElementById('pbar').style.width = (job.percent || 0) + '%';
    document.getElementById('pmsg').textContent =
      (job.message || 'Çalışıyor...') + '  %' + Math.round(job.percent || 0) +
      '  ·  ' + job.elapsed + ' sn';
    document.getElementById('steps').innerHTML = stepsHtml(job.percent || 0, job.status);
    if (job.status === 'done') {
      clearInterval(timer);
      document.getElementById('go').disabled = false;
      renderResult(job.result);
    } else if (job.status === 'error') {
      clearInterval(timer);
      document.getElementById('go').disabled = false;
      document.getElementById('pmsg').innerHTML =
        '<span class="err">' + (job.error || 'İşlem başarısız.') + '</span>';
    }
  } catch (e) {
    document.getElementById('pmsg').textContent = 'Bağlantı hatası, tekrar deneniyor...';
  }
}

document.getElementById('go').addEventListener('click', async () => {
  const url = document.getElementById('url').value.trim();
  if (!url) { alert('Önce bir video linki yapıştır.'); return; }
  const range = readFree();
  if (!(range.min >= 0) || !(range.max > range.min)) {
    alert('Süre aralığı geçersiz. Alt sınır üst sınırdan küçük olmalı.');
    return;
  }
  document.getElementById('go').disabled = true;
  document.getElementById('resultCard').classList.add('hidden');
  document.getElementById('progressCard').classList.remove('hidden');
  document.getElementById('pmsg').textContent = 'İstek gönderiliyor...';
  try {
    const res = await fetch('/api/klip/jobs', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        url: url, count: count, min: range.min, max: range.max,
        face: face, hook: document.getElementById('hook').value.trim()
      })
    });
    const job = await res.json();
    if (res.status !== 202) {
      document.getElementById('pmsg').innerHTML = '<span class="err">' + (job.error || 'İstek reddedildi.') + '</span>';
      document.getElementById('go').disabled = false;
      return;
    }
    jobId = job.id;
    if (timer) clearInterval(timer);
    timer = setInterval(poll, 1500);
    poll();
  } catch (e) {
    document.getElementById('pmsg').innerHTML = '<span class="err">Sunucuya ulaşılamadı.</span>';
    document.getElementById('go').disabled = false;
  }
});
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "ShortsUI/1.0"

    def log_message(self, fmt: str, *args) -> None:  # sessiz günlük
        pass

    # ---------- yardımcılar ----------
    def _json(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _html(self, text: str) -> None:
        body = text.encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _safe_video(self, encoded: str) -> Path | None:
        name = Path(encoded).name
        if not name.endswith(".mp4"):
            return None
        slug = name[:-4]
        path = config.VIDEOS / slug / "video.mp4"
        if not path.is_file():
            return None
        return path

    def _send_file(
        self,
        path: Path,
        attachment: bool,
        content_type: str = "video/mp4",
        filename: str | None = None,
    ) -> None:
        size = path.stat().st_size
        range_header = self.headers.get("Range")
        start, end = 0, size - 1
        partial = False
        if range_header and range_header.startswith("bytes="):
            spec = range_header[len("bytes="):].split(",")[0]
            first, _, last = spec.partition("-")
            try:
                if first:
                    start = int(first)
                    if last:
                        end = min(int(last), size - 1)
                elif last:
                    start = max(0, size - int(last))
                partial = True
            except ValueError:
                start, end, partial = 0, size - 1, False
        length = end - start + 1
        self.send_response(HTTPStatus.PARTIAL_CONTENT if partial else HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if attachment:
            self.send_header(
                "Content-Disposition",
                f"attachment; filename*=UTF-8''{quote(filename or path.name)}",
            )
        self.end_headers()
        with path.open("rb") as fh:
            fh.seek(start)
            remaining = length
            while remaining > 0:
                chunk = fh.read(min(65536, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    break
                remaining -= len(chunk)

    # ---------- yollar ----------
    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._html(PAGE)
            return
        if path == "/api/stats":
            self._json({"busy": MANAGER.busy(), "waiting": MANAGER.waiting()})
            return
        if path.startswith("/api/jobs/"):
            job = MANAGER.get(path.rsplit("/", 1)[-1])
            if job is None:
                self._json({"error": "İş bulunamadı"}, 404)
                return
            self._json(job.to_dict())
            return
        if path.startswith("/video/") or path.startswith("/download/"):
            video = self._safe_video(path.split("/", 2)[-1])
            if video is None:
                self._json({"error": "Video bulunamadı"}, 404)
                return
            self._send_file(video, attachment=path.startswith("/download/"))
            return
        if path in ("/klip", "/klip/"):
            self._html(KLIP_PAGE)
            return
        if path.startswith("/api/klip/jobs/"):
            job = KLIP.get(path.rsplit("/", 1)[-1])
            if job is None:
                self._json({"error": "İş bulunamadı"}, 404)
                return
            self._json(job.to_dict())
            return
        if path.startswith("/api/klip/stats"):
            self._json({"busy": KLIP.busy(), "waiting": KLIP.waiting()})
            return
        if path.startswith("/output/") or path.startswith("/download-output/"):
            found = self._safe_output(path)
            if found is None:
                self._json({"error": "Dosya bulunamadı"}, 404)
                return
            target, content_type = found
            self._send_file(
                target,
                attachment=path.startswith("/download-output/"),
                content_type=content_type,
            )
            return
        self._json({"error": "Bulunamadı"}, 404)

    def _safe_output(self, path: str) -> tuple[Path, str] | None:
        parts = [p for p in path.split("/") if p]
        if len(parts) != 3:
            return None
        _prefix, folder, name = parts
        if folder != Path(folder).name or name != Path(name).name:
            return None
        base = klip_config.OUTPUT / folder
        target = base / name
        if not target.is_file():
            return None
        types = {
            ".mp4": "video/mp4",
            ".zip": "application/zip",
            ".txt": "text/plain; charset=utf-8",
            ".json": "application/json; charset=utf-8",
        }
        suffix = target.suffix.lower()
        if suffix not in types:
            return None
        return target, types[suffix]

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/api/klip/jobs":
            self._post_klip()
            return
        if path != "/api/jobs":
            self._json({"error": "Bulunamadı"}, 404)
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            self._json({"error": "Geçersiz istek"}, 400)
            return
        topic = str(data.get("topic", "")).strip()[:120]
        # Worker gibi davran: ikinci istek reddedilmez, kuyruğa girer.
        job = MANAGER.submit(topic)
        self._json(job.to_dict(), HTTPStatus.ACCEPTED)

    def _post_klip(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            self._json({"error": "Geçersiz istek."}, 400)
            return
        url = str(data.get("url", "")).strip()[:1000]
        if not url.startswith(("http://", "https://")) or " " in url:
            self._json({"error": "Geçerli bir video linki yapıştırın."}, 400)
            return
        try:
            count = int(data.get("count", 4))
            min_s = float(data.get("min", 10))
            max_s = float(data.get("max", 60))
        except (TypeError, ValueError):
            self._json({"error": "Klip sayısı veya süresi geçersiz."}, 400)
            return
        if count not in klip_config.COUNT_CHOICES:
            self._json({"error": "Klip sayısı geçersiz."}, 400)
            return
        if not (0 <= min_s < max_s <= 3600):
            self._json(
                {"error": "Süre aralığı geçersiz. Alt sınır üst sınırdan küçük olmalı."},
                400,
            )
            return
        # Worker ile aynı seçenekler: face=oto (varsayılan) veya kapali.
        face = str(data.get("face") or "oto")
        if face not in ("oto", "sol-ust", "sol-alt", "sag-ust", "sag-alt", "kapali"):
            face = "oto"
        hook = str(data.get("hook", "")).strip()[:60] or None
        job = KLIP.submit(
            url, count, min_s, max_s,
            None if face == "kapali" else face,
            float(data.get("face_size", 0.4) or 0.4),
            hook,
        )
        self._json(job.to_dict(), HTTPStatus.ACCEPTED)


def main() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Shorts arayüzü hazır: http://0.0.0.0:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
