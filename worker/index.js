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
    let host = "";
    try {
      host = new URL(url).hostname.toLowerCase();
    } catch (_) {
      host = "";
    }
    const isYoutube = ["youtube.com", "youtu.be", "youtube-nocookie.com"]
      .some((name) => host === name || host.endsWith("." + name));
    if (isYoutube) {
      return json(
        { error: "YouTube linki desteklenmiyor. Doğrudan video dosyası linki kullan. Örnek: " + EXAMPLE_URL },
        400,
        env,
        request,
      );
    }
    const count = COUNT_CHOICES.includes(num(body.count, 4)) ? num(body.count, 4) : 4;
    let startS = num(body.start, 10);
    let endS = num(body.end, 60);
    if (!(startS >= 0)) startS = 10;
    if (!(endS > startS)) endS = Math.max(60, startS + 10);
    if (endS > 600) endS = 600;
    workflow = "make-clips.yml";
    inputs = {
      url,
      count: String(count),
      start: String(Math.round(startS * 10) / 10),
      end: String(Math.round(endS * 10) / 10),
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
    return json({ error: "Bilinmeyen yol. /start veya /status kullanın." }, 404, env, request);
  },
};
