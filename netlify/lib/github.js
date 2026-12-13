// Shorts Studio panel arka ucu (Netlify Functions).
//
// Gizli degisken (Netlify -> Site settings -> Environment variables):
//   GITHUB_TOKEN  yalniz sunucuda durur, tarayiciya gitmez.
// Istegе bagli:
//   PAGES_URL     kliplerin yayin adresi
//
// Depo sabittir: mehmetpug561-cmd/shorts-studio, dal main.

const API = "https://api.github.com";
const OWNER = "mehmetpug561-cmd";
const REPO = "shorts-studio";
const BRANCH = "main";
const PAGES_URL = String(process.env.PAGES_URL || "https://mehmetpug561-cmd.github.io/shorts-studio").replace(/\/+$/, "");
const EXAMPLE_URL = "https://media.w3.org/2010/05/sintel/trailer.mp4";
const DEFAULT_CHANNEL = "UCJJMvEnTWsITUvH_K1fycIQ";

const COUNT_CHOICES = [1, 2, 4, 6, 10, 25];
const FACE_CHOICES = ["oto", "sol-ust", "sol-alt", "sag-ust", "sag-alt", "kapali"];
const FACE_SIZE_CHOICES = [0.35, 0.4, 0.5];

const HEADERS = {
  "content-type": "application/json; charset=utf-8",
  "cache-control": "no-store",
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET,POST,OPTIONS",
  "access-control-allow-headers": "content-type,x-panel-key",
};

function json(data, status) {
  return { statusCode: status || 200, headers: HEADERS, body: JSON.stringify(data) };
}

function preflight() {
  return { statusCode: 204, headers: HEADERS, body: "" };
}

function tokenMissing() {
  return json({ error: "Kurulum eksik: Netlify ortam degiskenlerinde GITHUB_TOKEN yok." }, 500);
}

function methodNotAllowed() {
  return json({ error: "Bu yol yalniz POST veya GET kabul eder." }, 405);
}

function readBody(event) {
  if (!event.body) return {};
  let text = event.body;
  if (event.isBase64Encoded) text = Buffer.from(text, "base64").toString("utf8");
  try {
    return JSON.parse(text);
  } catch (e) {
    return null;
  }
}

async function gh(path, init) {
  const response = await fetch(`${API}${path}`, {
    ...init,
    headers: {
      accept: "application/vnd.github+json",
      authorization: `Bearer ${process.env.GITHUB_TOKEN}`,
      "user-agent": "shorts-studio-netlify",
      "x-github-api-version": "2022-11-28",
      ...(init && init.headers ? init.headers : {}),
    },
  });
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch (e) {
    data = { raw: text };
  }
  return { ok: response.ok, status: response.status, data };
}

function num(value, fallback) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

async function dispatch(workflow, inputs) {
  return gh(`/repos/${OWNER}/${REPO}/actions/workflows/${workflow}/dispatches`, {
    method: "POST",
    body: JSON.stringify({ ref: BRANCH, inputs }),
  });
}

async function latestRun(workflow) {
  const runs = await gh(`/repos/${OWNER}/${REPO}/actions/workflows/${workflow}/runs?per_page=1`);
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

// Klipler gh-pages dalinda durur; info.json icinden liste cikarilir.
async function publishedClips() {
  const listing = await gh(`/repos/${OWNER}/${REPO}/contents/klipler?ref=gh-pages`);
  if (!listing.ok || !Array.isArray(listing.data)) return [];
  const out = [];
  for (const folder of listing.data.filter((item) => item.type === "dir").slice(0, 3)) {
    const files = await gh(`/repos/${OWNER}/${REPO}/contents/klipler/${folder.name}?ref=gh-pages`);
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
        url: `${PAGES_URL}/klipler/${folder.name}/${clip.file}`,
      }));
    if (clips.length) out.push({ folder: folder.name, source: data.source_url || "", clips });
  }
  return out;
}

async function status() {
  const [clips, watch, video] = await Promise.all([
    latestRun("make-clips.yml"),
    latestRun("watch-channel.yml"),
    latestRun("make-video.yml"),
  ]);
  return json({
    ok: true,
    clips_run: clips,
    watch_run: watch,
    video_run: video,
    published: await publishedClips(),
  });
}

// Klip isi gercek yuzdeyi progress.json olarak main'e yazar.
async function repoProgress(runId) {
  const res = await gh(`/repos/${OWNER}/${REPO}/contents/progress.json?ref=${BRANCH}`);
  if (!res.ok || !res.data) return null;
  let text = "";
  if (res.data.content) {
    try {
      text = Buffer.from(String(res.data.content).replace(/\n/g, ""), "base64").toString("utf8");
    } catch (e) {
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
  } catch (e) {
    return null;
  }
  if (String(data.run_id || "") !== String(runId)) return null;
  const stamp = Date.parse(data.updated_at || "");
  if (Number.isFinite(stamp) && Date.now() - stamp > 20 * 60 * 1000) return null;
  const percent = Number(data.percent);
  if (!Number.isFinite(percent)) return null;
  return { percent: Math.max(0, Math.min(100, percent)), message: String(data.message || "") };
}

async function progress(workflow) {
  const run = await latestRun(workflow);
  if (!run) {
    return json({ ok: true, percent: 0, message: "Calisma bulunamadi.", run: null, step: "" });
  }
  const real = workflow === "make-clips.yml" ? await repoProgress(run.id) : null;
  const jobsRes = await gh(`/repos/${OWNER}/${REPO}/actions/runs/${run.id}/jobs?per_page=20`);
  const job = jobsRes.ok && jobsRes.data && Array.isArray(jobsRes.data.jobs) ? jobsRes.data.jobs[0] : null;
  const steps = job && Array.isArray(job.steps) ? job.steps : [];
  let percent = 0;
  let message = run.status;
  let stepName = "";
  if (run.status === "completed") {
    if (run.conclusion === "success") {
      percent = 100;
      message = "Bitti. Sonuc yayinda.";
    } else {
      percent = 0;
      message = "Calisma " + (run.conclusion || "basarisiz") + ".";
    }
  } else if (real) {
    percent = real.percent;
    message = real.message || "Ilerliyor";
    stepName = "progress.json";
  } else {
    const current = steps.find((s) => s.status !== "completed") || (steps.length ? steps[steps.length - 1] : null);
    stepName = current ? current.name : run.status || "";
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
  return json({ ok: true, percent: Math.round(percent), message, step: stepName, run });
}

function clipInputs(body) {
  const url = String(body.url || "").trim();
  if (!/^https?:\/\/\S+$/i.test(url)) {
    return { error: "Video linki gecersiz. http ile baslayan bir link yazin. Ornek: " + EXAMPLE_URL };
  }
  const count = COUNT_CHOICES.includes(num(body.count, 4)) ? num(body.count, 4) : 4;
  let startS = num(body.start, 10);
  let endS = num(body.end, 60);
  if (!(startS >= 0)) startS = 10;
  if (!(endS > startS)) endS = Math.max(60, startS + 10);
  if (endS > 600) endS = 600;
  const face = FACE_CHOICES.includes(String(body.face || "kapali")) ? String(body.face) : "kapali";
  const hook = String(body.hook || "").trim().slice(0, 60);
  const parsedFaceSize = Number(body.face_size);
  const faceSize = FACE_SIZE_CHOICES.includes(parsedFaceSize) ? parsedFaceSize : 0.4;
  return {
    inputs: {
      url,
      count: String(count),
      start: String(Math.round(startS * 10) / 10),
      end: String(Math.round(endS * 10) / 10),
      face,
      face_size: String(faceSize),
      hook,
    },
  };
}

module.exports = {
  json,
  preflight,
  tokenMissing,
  methodNotAllowed,
  readBody,
  gh,
  dispatch,
  latestRun,
  status,
  progress,
  clipInputs,
  DEFAULT_CHANNEL,
};
