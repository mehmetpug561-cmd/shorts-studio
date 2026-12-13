// GET: isin yuzdesi ve adimi. ?workflow=make-video.yml ile video isi sorulur.
const lib = require("../lib/github.js");

exports.handler = async (event) => {
  if (event.httpMethod === "OPTIONS") return lib.preflight();
  if (event.httpMethod !== "GET") return lib.methodNotAllowed();
  if (!process.env.GITHUB_TOKEN) return lib.tokenMissing();

  const query = event.queryStringParameters || {};
  const workflow = query.workflow === "make-video.yml" ? "make-video.yml" : "make-clips.yml";
  return lib.progress(workflow);
};
