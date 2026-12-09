#!/usr/bin/env python3
"""YouTube'a klip yükleme (isteğe bağlı, varsayılan kapalı).

Kimlik yoksa hiçbir şey yapmaz ve "YouTube bağlı değil" yazar.

    python3 youtube_upload.py --video output/<slug>/clip_01.mp4 --title "Başlık"

Gerekli dosyalar:
    youtube/client_secret.json   Google Cloud OAuth istemcisi (masaüstü)
    youtube/token.json           izin verilmiş kullanıcı jetonu

Gerekli paketler (kurulu değilse yükleme atlanır):
    pip install google-api-python-client google-auth-oauthlib
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SECRET = ROOT / "youtube" / "client_secret.json"
TOKEN = ROOT / "youtube" / "token.json"
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def credentials_ready() -> bool:
    return SECRET.is_file() and TOKEN.is_file()


def upload(video: Path, title: str, description: str, tags: list[str]) -> int:
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
    except ImportError:
        print("YouTube bağlı değil: google-api-python-client kurulu değil. Yükleme atlandı.")
        return 0

    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        TOKEN.write_text(creds.to_json(), encoding="utf-8")

    if not title.strip():
        title = video.stem
    if len(title) > 95:
        title = title[:94].rstrip() + "…"
    if "#Shorts" not in title and "#shorts" not in title.casefold():
        title = f"{title} #Shorts"

    youtube = build("youtube", "v3", credentials=creds)
    body = {
        "snippet": {
            "title": title,
            "description": description or "Kısa bir video. #Shorts",
            "tags": tags or ["shorts"],
            "categoryId": "24",
        },
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(str(video), mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"Yükleniyor: %{int(status.progress() * 100)}")
    print(f"Yüklendi: https://youtu.be/{response['id']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Klibi YouTube'a yükler.")
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--title", default="")
    parser.add_argument("--description", default="")
    parser.add_argument("--tags", default="shorts")
    args = parser.parse_args()

    if not credentials_ready():
        print("YouTube bağlı değil: youtube/client_secret.json veya youtube/token.json yok.")
        print("Yükleme atlandı.")
        return 0
    if not args.video.is_file():
        print(f"HATA: video yok: {args.video}")
        return 1
    tags = [t.strip() for t in args.tags.split(",") if t.strip()]
    return upload(args.video, args.title, args.description, tags)


if __name__ == "__main__":
    sys.exit(main())
