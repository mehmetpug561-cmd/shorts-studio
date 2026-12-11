"""Gerçek ilerlemeyi progress.json olarak main'e yazar.

Panel bu dosyayı okur; böylece yüzde tahmin değil, işin kendi ölçümü olur.
Yalnızca GitHub Actions içinde çalışır ve en çok ~8 kez commit eder.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

PROGRESS_FILE = Path(__file__).resolve().parent.parent / "progress.json"


def publish_progress(percent: float, message: str, kind: str = "clip") -> bool:
    """Dosyayı yaz, commit et, main'e gönder. Hata işi durdurmaz."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return False
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not repo or not token:
        return False
    payload = {
        "run_id": os.environ.get("GITHUB_RUN_ID", ""),
        "kind": kind,
        "percent": int(round(max(0.0, min(100.0, percent)))),
        "message": message,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    try:
        PROGRESS_FILE.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        remote = f"https://x-access-token:{token}@github.com/{repo}"

        def run(args: list[str]):
            return subprocess.run(
                args, cwd=str(PROGRESS_FILE.parent),
                capture_output=True, text=True, timeout=60,
            )

        run(["git", "add", "progress.json"])
        commit = run([
            "git", "-c", "user.name=github-actions[bot]",
            "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
            "commit", "-m", f"ilerleme: %{payload['percent']} {message}",
        ])
        if commit.returncode != 0:
            return False
        push = run(["git", "push", remote, "HEAD:main"])
        if push.returncode != 0:
            run(["git", "pull", "--rebase", "--autostash", remote, "main"])
            push = run(["git", "push", remote, "HEAD:main"])
        return push.returncode == 0
    except Exception:  # noqa: BLE001
        return False
