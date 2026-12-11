// Shorts Studio panel sunucusu (Cloudflare Worker, ücretsiz plan).
//
// Gizli değişkenler (Worker → Settings → Variables):
//   GITHUB_TOKEN  (secret)  depoya workflow tetikleme yetkisi olan ince jeton
// Değişkenler (vars):
//   GITHUB_OWNER = mehmetpug561-cmd
//   GITHUB_REPO  = shorts-studio
//   PAGES_URL    = https://mehmetpug561-cmd.github.io/shorts-studio
//   PANEL_KEY    = (isteğe bağlı) panelden gelen basit anahtar

const API = "https://api.github.com";
const EXAMPLE_URL = "https://media.w3.org/2010/05/sintel/trailer.mp4";

function cors(origin) {
  return {
    "access-control-allow-origin": origin || "*",
    "access-control-allow-methods": "GET,POST,OPTIONS",
    "access-control-allow-headers": "content-type,x-panel-key",
    "access-control-max-age": "86400",
  };
}

function json(data, status, env, request) {
  return new Response(JSON.stringify(data), {
    status: status || 200,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      ...cors(request.headers.get("origin")),
    },
  });
}

async function gh(env, path, init) {
  const response = await fetch(`${API}${path}`, {
    ...init,
    headers: {
      accept: "application/vnd.github+json",
      authorization: `Bearer ${env.GITHUB_TOKEN}`,
      "user-agent": "shorts-studio-worker",
      "x-github-api-version": "2022-11-28",
      ...(init && init.headers ? init.headers : {}),
    },
  });
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch (_) {
    data = { raw: text };
  }
  return { ok: response.ok, status: response.status, data };
}

function num(value, fallback) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

const COUNT_CHOICES = [1, 2, 4, 6, 10, 25];

async function start(env, body, request) {
  const kind = ["video", "watch"].includes(body.kind) ? body.kind : "clip";
  let workflow;
  let inputs;

  if (kind === "watch") {
    workflow = "watch-channel.yml";
    inputs = {
      channel_id: String(body.channel_id || "").slice(0, 64),
      force_on: Boolean(body.force_on),
    };
  } else if (kind === "video") {
    workflow = "make-video.yml";
    inputs = { topic: String(body.topic || "").slice(0, 120) };
  } else {
    const url = String(body.url || "").trim();
    if (!/^https?:\/\/\S+$/i.test(url)) {
      return json({ error: "Video linki geçersiz. http ile başlayan bir link yazın. Örnek: " + EXAMPLE_URL }, 400, env, request);
    }
    // YouTube ve sayfa linkleri kabul edilir; iş akışı yt-dlp ile indirir.
    const count = COUNT_CHOICES.includes(num(body.count, 4)) ? num(body.count, 4) : 4;
    let startS = num(body.start, 10);
    let endS = num(body.end, 60);
    if (!(startS >= 0)) startS = 10;
    if (!(endS > startS)) endS = Math.max(60, startS + 10);
    if (endS > 600) endS = 600;
    const faceChoices = ["sol-ust", "sol-alt", "sag-ust", "sag-alt", "kapali"];
    const face = faceChoices.includes(String(body.face || "kapali")) ? String(body.face) : "kapali";
    const hook = String(body.hook || "").trim().slice(0, 60);
    const faceSizeChoices = [0.35, 0.4, 0.5];
    const parsedFaceSize = Number(body.face_size);
    const faceSize = faceSizeChoices.includes(parsedFaceSize) ? parsedFaceSize : 0.4;
    workflow = "make-clips.yml";
    inputs = {
      url,
      count: String(count),
      start: String(Math.round(startS * 10) / 10),
      end: String(Math.round(endS * 10) / 10),
      face: face,
      face_size: String(faceSize),
      hook: hook,
    };
  }

  const dispatch = await gh(env, `/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/actions/workflows/${workflow}/dispatches`, {
    method: "POST",
    body: JSON.stringify({ ref: "main", inputs }),
  });
  if (!dispatch.ok) {
    return json(
      { error: "GitHub isteği reddedildi.", detail: dispatch.data, status: dispatch.status },
      502,
      env,
      request,
    );
  }
  return json({ ok: true, kind, workflow, inputs }, 200, env, request);
}

async function latestRun(env, workflow) {
  const runs = await gh(env, `/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/actions/workflows/${workflow}/runs?per_page=1`);
  if (!runs.ok || !runs.data || !Array.isArray(runs.data.workflow_runs)) return null;
  const run = runs.data.workflow_runs[0];
  if (!run) return null;
  return {
    id: run.id,
    status: run.status,
    conclusion: run.conclusion,
    created_at: run.created_at,
    updated_at: run.updated_at,
    title: run.display_title,
    url: run.html_url,
  };
}

async function publishedClips(env) {
  const listing = await gh(env, `/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/contents/klipler?ref=gh-pages`);
  if (!listing.ok || !Array.isArray(listing.data)) return [];
  const out = [];
  for (const folder of listing.data.filter((item) => item.type === "dir").slice(0, 3)) {
    const files = await gh(env, `/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/contents/klipler/${folder.name}?ref=gh-pages`);
    if (!files.ok || !Array.isArray(files.data)) continue;
    const info = files.data.find((item) => item.name === "info.json");
    let data = {};
    if (info && info.download_url) {
      const raw = await fetch(info.download_url);
      if (raw.ok) data = await raw.json().catch(() => ({}));
    }
    const clips = (data.clips || [])
      .filter((clip) => clip.file)
      .map((clip) => ({
        file: clip.file,
        duration: clip.duration,
        size_mb: clip.size_mb,
        url: `${env.PAGES_URL}/klipler/${folder.name}/${clip.file}`,
      }));
    if (clips.length) out.push({ folder: folder.name, source: data.source_url || "", clips });
  }
  return out;
}

async function status(env, request) {
  const [clips, watch, video] = await Promise.all([
    latestRun(env, "make-clips.yml"),
    latestRun(env, "watch-channel.yml"),
    latestRun(env, "make-video.yml"),
  ]);
  return json(
    { ok: true, clips_run: clips, watch_run: watch, video_run: video, published: await publishedClips(env) },
    200,
    env,
    request,
  );
}

// Klip işi gerçek yüzdeyi progress.json olarak main'e yazar. Run numarası
// eşleşirse bu dosya kullanılır; yoksa adım tahminine dönülür.
async function repoProgress(env, runId) {
  const res = await gh(env, `/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/contents/progress.json?ref=main`);
  if (!res.ok || !res.data) return null;
  let text = "";
  if (res.data.content) {
    try {
      text = atob(String(res.data.content).replace(/\n/g, ""));
    } catch (_) {
      text = "";
    }
  } else if (res.data.download_url) {
    const raw = await fetch(res.data.download_url);
    if (raw.ok) text = await raw.text();
  }
  if (!text) return null;
  let data = null;
  try {
    data = JSON.parse(text);
  } catch (_) {
    return null;
  }
  if (String(data.run_id || "") !== String(runId)) return null;
  const stamp = Date.parse(data.updated_at || "");
  if (Number.isFinite(stamp) && Date.now() - stamp > 20 * 60 * 1000) return null;
  const percent = Number(data.percent);
  if (!Number.isFinite(percent)) return null;
  return { percent: Math.max(0, Math.min(100, percent)), message: String(data.message || "") };
}

async function progress(env, request) {
  const url = new URL(request.url);
  const workflow = url.searchParams.get("workflow") || "make-clips.yml";
  const run = await latestRun(env, workflow);
  if (!run) {
    return json({ ok: true, percent: 0, message: "Çalışma bulunamadı.", run: null, step: "" }, 200, env, request);
  }
  const real = workflow === "make-clips.yml" ? await repoProgress(env, run.id) : null;
  const jobsRes = await gh(env, `/repos/${env.GITHUB_OWNER}/${env.GITHUB_REPO}/actions/runs/${run.id}/jobs?per_page=20`);
  const job = (jobsRes.ok && jobsRes.data && Array.isArray(jobsRes.data.jobs)) ? jobsRes.data.jobs[0] : null;
  const steps = (job && Array.isArray(job.steps)) ? job.steps : [];
  let percent = 0;
  let message = run.status;
  let stepName = "";
  if (run.status === "completed") {
    if (run.conclusion === "success") {
      percent = 100;
      message = "Bitti. Sonuç yayında.";
    } else {
      percent = 0;
      message = "Çalışma " + (run.conclusion || "başarısız") + ".";
    }
  } else if (real) {
    percent = real.percent;
    message = real.message || "İlerliyor";
    stepName = "progress.json";
  } else {
    const current = steps.find((s) => s.status !== "completed") || (steps.length ? steps[steps.length - 1] : null);
    stepName = current ? current.name : (run.status || "");
    const stepMap = {
      "Set up job": 5,
      "Run actions/checkout@v4": 8,
      "Install ffmpeg": 12,
      "Install Python packages": 18,
      "Cache models": 20,
      "Install subtitle font": 22,
      "Choose topic": 30,
      "Produce video": 35,
      "Mark topic as used": 88,
      "Cut clips": 60,
      "Publish to GitHub Pages": 92,
      "Upload clips": 96,
      "Upload video": 96,
      "Complete job": 100,
    };
    percent = Object.prototype.hasOwnProperty.call(stepMap, stepName) ? stepMap[stepName] : 30;
    if (current && current.status === "in_progress" && current.started_at) {
      const elapsed = (Date.now() - new Date(current.started_at).getTime()) / 1000;
      if (stepName === "Cut clips") percent = Math.min(88, 60 + (elapsed / 240) * 28);
      if (stepName === "Produce video") {
        if (elapsed <= 240) percent = 35 + (elapsed / 240) * 40;
        else if (elapsed <= 960) percent = 75 + ((elapsed - 240) / 720) * 10;
        else percent = 85;
      }
    }
    message = stepName || run.status;
  }
  return json(
    { ok: true, percent: Math.round(percent), message, step: stepName, run },
    200,
    env,
    request,
  );
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: cors(request.headers.get("origin")) });
    }
    if (!env.GITHUB_TOKEN) {
      return json({ error: "Worker kurulumu eksik: GITHUB_TOKEN tanımlı değil." }, 500, env, request);
    }
    if (env.PANEL_KEY && request.headers.get("x-panel-key") !== env.PANEL_KEY) {
      return json({ error: "Panel anahtarı geçersiz." }, 401, env, request);
    }

    const url = new URL(request.url);
    if (url.pathname === "/start" && request.method === "POST") {
      let body = {};
      try {
        body = await request.json();
      } catch (_) {
        return json({ error: "Gövde JSON değil." }, 400, env, request);
      }
      return start(env, body, request);
    }
    if (url.pathname === "/status" && request.method === "GET") {
      return status(env, request);
    }
    if (url.pathname === "/progress" && request.method === "GET") {
      return progress(env, request);
    }
    return json({ error: "Bilinmeyen yol. /start, /status veya /progress kullanın." }, 404, env, request);
  },
};
