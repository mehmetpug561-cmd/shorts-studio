"""LLM çağrısı: anahtarlı ve anahtarsız uçlar, tüm denemelerin hata raporu.

Uçlar:
1. github.ai (GITHUB_TOKEN gerekir; openai/gpt-4o-mini ve yedekleri).
2. pollinations (anahtarsız; model adı "openai").
Ölü uç models.inference.ai.azure.com kaldırıldı: alan adı DNS'te çözülmüyor.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

GITHUB_MODELS_URL = "https://models.github.ai/inference/chat/completions"
POLLINATIONS_URL = "https://text.pollinations.ai/openai"

MODEL_ENDPOINTS = [
    {"name": "github.ai", "url": GITHUB_MODELS_URL, "kind": "github"},
    {"name": "pollinations", "url": POLLINATIONS_URL, "kind": "pollinations"},
]
GITHUB_MODELS_MODEL = os.environ.get("GITHUB_MODELS_MODEL", "openai/gpt-4o-mini")
MODEL_FALLBACKS = [
    GITHUB_MODELS_MODEL,
    "openai/gpt-4.1-mini",
    "openai/gpt-4o",
    "openai/gpt-4.1",
]
POLLINATIONS_MODEL = os.environ.get("POLLINATIONS_MODEL", "openai")


class ModelError(Exception):
    """Raised when every endpoint and model failed."""


def call_model(
    topic: str, system_prompt: str, token: str, model: str, url: str, kind: str
) -> str:
    """Tek model çağrısı. Sorun olursa ModelError yükseltir."""
    payload = {
        "model": model,
        "temperature": 0.3,
        "max_tokens": 900,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Konu: {topic}"},
        ],
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "shorts-studio/1.0",
    }
    if kind == "github" and token:
        headers["Authorization"] = f"Bearer {token}"
        headers["Accept"] = "application/vnd.github+json"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace").strip()
        raise ModelError(f"HTTP {error.code}: {detail[:200]}") from None
    except (urllib.error.URLError, TimeoutError) as error:
        raise ModelError(f"baglanti hatasi: {error}") from None

    if not body.strip():
        raise ModelError("bos yanit")
    if len(body) < 20:
        raise ModelError(f"kisa yanit: {body[:60]}")
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        raise ModelError(f"JSON degil: {body[:160]}") from None
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise ModelError(f"beklenmeyen yanit: {body[:160]}") from None


def generate(topic: str, system_prompt: str) -> str:
    """Uçları sırayla dener; hepsi düşerse ModelError ile tüm denemeleri yazar."""
    token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    problems: list[str] = []
    for endpoint in MODEL_ENDPOINTS:
        kind = str(endpoint.get("kind", "github"))
        if kind == "github":
            if not token:
                problems.append(f"{endpoint['name']}: GITHUB_TOKEN yok, atlandi")
                continue
            models = list(dict.fromkeys(MODEL_FALLBACKS))
        else:
            models = [POLLINATIONS_MODEL]
        for model in models:
            try:
                content = call_model(
                    topic, system_prompt, token, model, endpoint["url"], kind
                )
            except ModelError as error:
                problems.append(f"{endpoint['name']} / {model}: {error}")
                continue
            if content:
                return content
    raise ModelError(
        "Model çağrısı başarısız (tüm denemeler): " + " | ".join(problems[:6])
    )
