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

async function ghhM�