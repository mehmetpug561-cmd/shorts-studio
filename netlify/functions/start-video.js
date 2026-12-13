// POST ile video isi baslatir: make-video.yml tetiklenir.
const lib = require("../lib/github.js");

exports.handler = async (event) => {
  if (event.httpMethod === "OPTIONS") return lib.preflight();
  if (event.httpMethod !== "POST") return lib.methodNotAllowed();
  if (!process.env.GITHUB_TOKEN) return lib.tokenMissing();

  const body = lib.readBody(event);
  if (!body) return lib.json({ error: "Govde JSON degil." }, 400);

  const inputs = { topic: String(body.topic || "").slice(0, 120) };
  const sent = await lib.dispatch("make-video.yml", inputs);
  if (!sent.ok) {
    return lib.json({ error: "GitHub istegi reddedildi.", detail: sent.data, status: sent.status }, 502);
  }
  return lib.json({ ok: true, kind: "video", workflow: "make-video.yml", inputs });
};
