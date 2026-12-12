// Panel ilerleme çubuğu: 2 saniyede bir yenilenir, yüzde asla yerinde saymaz.
// panel_patch.py bu dosyayı gh-pages'e kopyalar ve index.html'e ekler.
(function () {
  const POLL_MS = 2000;
  const SLOW_MS = 10000;
  const STUCK_MS = 30000;

  function fmtAge(ms) {
    const sec = Math.max(0, Math.round(ms / 1000));
    return sec + ' sn önce';
  }

  function ensureUi(opts) {
    let bar = opts.bar;
    let txt = opts.txt;
    if (!bar || !txt) {
      let host = document.getElementById('video-progress');
      if (!host) {
        host = document.createElement('div');
        host.id = 'video-progress';
        const note = document.getElementById('video-note');
        if (note && note.parentNode) note.parentNode.insertBefore(host, note.nextSibling);
        host.innerHTML =
          '<div class="hint" id="video-progress-text">Hazırlanıyor...</div>' +
          '<div style="height:8px;background:#0f131c;border-radius:8px;overflow:hidden;margin:8px 0 4px">' +
          '<div id="video-progress-bar" style="height:100%;width:0%;background:var(--accent);transition:width .4s"></div></div>';
      }
      txt = document.getElementById('video-progress-text');
      bar = document.getElementById('video-progress-bar');
    }
    return { bar, txt };
  }

  // İş kendi yüzdesini progress.json olarak main'e yazar (herkese açık).
  const REPO_PROGRESS =
    'https://raw.githubusercontent.com/mehmetpug561-cmd/shorts-studio/main/progress.json';

  async function repoProgress(kind) {
    try {
      const res = await fetch(REPO_PROGRESS + '?t=' + Date.now(), { cache: 'no-store' });
      if (!res.ok) return null;
      const data = await res.json();
      if ((data.kind || 'clip') !== kind) return null;
      const stamp = Date.parse(data.updated_at || '');
      if (Number.isFinite(stamp) && Date.now() - stamp > 20 * 60 * 1000) return null;
      const percent = Number(data.percent);
      if (!Number.isFinite(percent)) return null;
      return {
        percent: percent,
        message: data.message || 'İlerliyor',
        run_id: data.run_id || '',
        updated_at: data.updated_at || '',
        run: null,
      };
    } catch (e) {
      return null;
    }
  }

  async function progressData(kind) {
    const path = kind === 'video' ? '/progress?workflow=make-video.yml' : '/progress';
    if (typeof window.call === 'function') return window.call(path);
    const base = ((window.PANEL && window.PANEL.worker) || '').replace(/\/$/, '');
    const res = await fetch(base + path);
    return res.json();
  }

  async function watchProgress(opts) {
    const kind = opts.kind === 'video' ? 'video' : 'clip';
    const ui = ensureUi(opts);
    const box = opts.box;
    let shown = 0;
    let lastData = Date.now();
    let lastChange = Date.now();
    let lastRunId = '';
    const watchStart = Date.now();

    while (true) {
      let data = null;
      try {
        let worker = null;
        try {
          worker = await progressData(kind);
        } catch (e) {
          worker = null;
        }
        const repo = await repoProgress(kind);
        lastData = Date.now();
        data = worker || { percent: 0, message: 'Durum alınıyor', run: null };
        // Gerçek yüzde yalnız aynı çalışmaya (run id) aitse kullanılır:
        // böylece bayat dosya eski yüzdeyi göstermez.
        const sameRun =
          repo && worker && worker.run && String(repo.run_id) === String(worker.run.id);
        if (sameRun && !(repo.percent >= 100 && worker.run.status !== 'completed')) {
          data = { percent: repo.percent, message: repo.message, run: worker.run };
        } else if (repo && !worker) {
          data = repo;
        }
        // Panel açılmadan önce bitmiş eski iş gösterilmez: yeni iş beklenir.
        if (
          data.run && data.run.status === 'completed' && data.run.created_at &&
          Date.parse(data.run.created_at) < watchStart - 60000
        ) {
          data = { percent: 0, message: 'Yeni iş başlıyor...', run: null };
        }
        // Yeni iş başladıysa yüzde ve damga sıfırlanır; eski işin yüzdesi gösterilmez.
        const runId = data.run && data.run.id ? String(data.run.id) : '';
        if (runId && runId !== lastRunId) {
          lastRunId = runId;
          shown = 0;
          lastChange = Date.now();
          lastData = Date.now();
        }
      } catch (e) {
        ui.txt.textContent = 'Durum alınamadı: ' + e.message + ' · Son güncelleme: ' + fmtAge(Date.now() - lastData);
        await new Promise((r) => setTimeout(r, POLL_MS));
        continue;
      }

      const real = Math.max(0, Math.min(100, Number(data.percent || 0)));
      const run = data.run || null;

      if (real >= 100 || (run && run.conclusion === 'success' && real >= 95)) {
        ui.bar.style.width = '100%';
        ui.txt.textContent = 'Bitti · %100 · Son güncelleme: 0 sn önce';
        if (box && typeof window.note === 'function') window.note(box, 'Bitti. Sonuç yayında.', 'ok');
        if (kind === 'clip') setTimeout(() => location.reload(), 4000);
        return;
      }
      if (run && run.conclusion && run.conclusion !== 'success') {
        ui.txt.textContent = 'Çalışma ' + run.conclusion + ' · %' + shown;
        if (box && typeof window.note === 'function')
          window.note(box, 'Çalışma ' + run.conclusion + '. ' + (run.url || ''), 'err');
        return;
      }

      if (real > shown) {
        shown = real;
        lastChange = Date.now();
      } else {
        // Gerçek yüzde artmadıysa +1 artır; 100'ü geçme.
        shown = Math.min(99, shown + 1);
      }

      const quiet = Date.now() - lastChange;
      let state = '';
      if (quiet >= STUCK_MS) state = ' · takılmış olabilir';
      else if (quiet >= SLOW_MS) state = ' · yavaş';

      ui.bar.style.width = Math.min(100, shown) + '%';
      ui.txt.textContent =
        (data.message || 'Çalışıyor') + ' · %' + shown +
        ' · Son güncelleme: ' + fmtAge(Date.now() - lastData) + state;

      await new Promise((r) => setTimeout(r, POLL_MS));
    }
  }

  window.watchProgress = watchProgress;
})();
