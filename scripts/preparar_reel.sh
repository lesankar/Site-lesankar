#!/usr/bin/env bash
# Deixa um vídeo de reel dentro da especificação da API do Instagram antes de ir para a agenda.
# Uso: scripts/preparar_reel.sh entrada.mp4 midia/instagram/reel-NN-nome.mp4
# Vídeo H.264 High 1080x1920 30 fps sem B-frames, áudio AAC 48 kHz 128 kbps estéreo,
# moov no começo do arquivo (faststart). A imagem fica praticamente igual (CRF 20).
set -euo pipefail
[ $# -eq 2 ] || { echo "uso: $0 entrada.mp4 saida.mp4" >&2; exit 1; }
ffmpeg -nostdin -loglevel error -y -i "$1" -map 0:v:0 -map '0:a:0?' \
  -vf "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2" \
  -c:v libx264 -preset slow -crf 20 -profile:v high -level 4.1 -pix_fmt yuv420p -r 30 -g 60 -bf 0 \
  -c:a aac -b:a 128k -ar 48000 -ac 2 -movflags +faststart -map_metadata -1 "$2"
ffprobe -v error -show_entries stream=codec_name,width,height,sample_rate,bit_rate:format=duration -of compact "$2"
