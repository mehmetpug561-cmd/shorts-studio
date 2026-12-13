// POST ile klip isi baslatir: make-clips.yml tetiklenir.
// Govde: {kind, url, count, start, end, face, face_size, hook}
const lib = require("../lib/github.js");

exports.handler = async (event) => {
  if (event.httpMethod === "OPTIONS") return lib.preflight();
  if (event.httpMethod !== "POST") return lib.methodNotAllowed();
  if (!process.env.GITHUB_TOKEN) return lib.tokenMissing();

  const body = lib.readBody(event);
  if (!body) return lib.json({ error: "Govde JSON degil." }, 400);

  const parsed = lib.clipInputs(body);
  if (parsed.error) return lib.json({ error: parsed.error }, 400);

  const sent = await lib.dispatch("make-clips.yml", parsed.inputs);
  if (!sent.ok) {
    return lib.json({ error: "GitHub istegi reddedildi.", detail: sent.data, status: sent.status }, 502);
  }
  return lib.json({ ok: true, kind: "clip", workflow: "make-clips.yml", inputs: parsed.inputs });
};
