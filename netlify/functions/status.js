// GET: son klip, video ve kanal calismasinin durumu ile yayindaki klipler.
const lib = require("../lib/github.js");

exports.handler = async (event) => {
  if (event.httpMethod === "OPTIONS") return lib.preflight();
  if (event.httpMethod !== "GET") return lib.methodNotAllowed();
  if (!process.env.GITHUB_TOKEN) return lib.tokenMissing();
  return lib.status();
};
