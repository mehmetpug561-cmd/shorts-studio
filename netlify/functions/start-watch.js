// POST ile kanal kontrolunu baslatir: watch-channel.yml tetiklenir.
const lib = require("../lib/github.js");

exports.handler = async (event) => {
  if (event.httpMethod === "OPTIONS") return lib.preflight();
  if (event.httpMethod !== "POST") return lib.methodNotAllowed();
  if (!process.env.GITHUB_TOKEN) return lib.tokenMissing();

  const body = lib.readBody(event);
  if (!body) return lib.json({ error: "Govde JSON degil." }, 400);

  const inputs = {
    channel_id: String(body.channel_id || lib.DEFAULT_CHANNEL).slice(0, 64),
    force_on: Boolean(body.force_on),
  };
  const sent = await lib.dispatch("watch-channel.yml", inputs);
  if (!sent.ok) {
    return lib.json({ error: "GitHub istegi reddedildi.", detail: sent.data, status: sent.status }, 502);
  }
  return lib.json({ ok: true, kind: "watch", workflow: "watch-channel.yml", inputs });
};
