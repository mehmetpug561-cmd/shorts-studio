#!/usr/bin/env bash
# ffmpeg ve altyazı fontunu hazırlar. Root gerekmez.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p tools tmp assets/fonts

FONT_URL="https://raw.githubusercontent.com/google/fonts/main/ofl/archivoblack/ArchivoBlack-Regular.ttf"

install_font() {
  if [ -s assets/fonts/ArchivoBlack-Regular.ttf ]; then
    echo "font hazır."
  else
    echo "Altyazı fontu indiriliyor..."
    curl -L --fail -o assets/fonts/ArchivoBlack-Regular.ttf "$FONT_URL"
    echo "font kuruldu."
  fi
}

if [ "${1:-}" = "--font-only" ]; then
  install_font
  exit 0
fi

if command -v ffmpeg >/dev/null 2>&1; then
  echo "ffmpeg sistemde hazır: $(command -v ffmpeg)"
elif [ -x tools/ffmpeg ] && [ -x tools/ffprobe ]; then
  echo "tools/ffmpeg hazır."
else
  echo "Statik ffmpeg indiriliyor..."
  curl -L --fail -o tmp/ffmpeg.tar.xz \
    https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz
  tar -xf tmp/ffmpeg.tar.xz -C tmp
  cp tmp/ffmpeg-*-static/ffmpeg tmp/ffmpeg-*-static/ffprobe tools/
  chmod +x tools/ffmpeg tools/ffprobe
  rm -rf tmp/ffmpeg.tar.xz tmp/ffmpeg-*-static
  echo "tools/ffmpeg kuruldu."
fi

install_font
python3 -m pip install -r requirements.txt
echo "Kurulum bitti."
