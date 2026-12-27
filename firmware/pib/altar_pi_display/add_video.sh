#!/bin/bash
# Turn any video into an altar background: 1920x1080, 30 fps, H.264, no sound, and with its
# end faded into its start so it loops without a jump.
#   ./add_video.sh <file or URL> <name>        -> videos/<name>.mp4
set -euo pipefail
if [ $# -ne 2 ] || ! [[ "$2" =~ ^[a-z0-9_-]{1,40}$ ]] || [ "$2" = none ]; then
  echo "usage: $0 <file or URL> <name>   (name: a-z 0-9 _ -, not 'none')" >&2
  exit 1
fi
here="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$here/videos"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
src="$1"
case "$src" in
  https://*|http://*) curl -fL --retry 3 -o "$tmp/in" "$src"; src="$tmp/in" ;;
esac
len="$(ffprobe -v error -select_streams v:0 -show_entries format=duration -of csv=p=0 "$src")"
# Start 1 s in, and over the last second fade to the first second of the clip.
at="$(awk -v d="$len" 'BEGIN { if (d < 3) exit 1; printf "%.3f", d - 2.1 }')" \
  || { echo "the clip must be at least 3 seconds long" >&2; exit 1; }
end="$(awk -v d="$len" 'BEGIN { printf "%.3f", d - 0.1 }')"
fit="fps=30,scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,setsar=1,format=yuv420p"
nice ffmpeg -nostdin -y -loglevel error -stats -i "$src" -an -filter_complex "
  [0:v]$fit,split[a][b];
  [a]trim=1:$end,setpts=PTS-STARTPTS,fps=30[body];
  [b]trim=0:1,setpts=PTS-STARTPTS,fps=30[head];
  [body][head]xfade=transition=fade:duration=1:offset=$at[v]" \
  -map "[v]" -c:v libx264 -preset medium -crf 21 -maxrate 12M -bufsize 24M \
  -movflags +faststart "$tmp/out.mp4"
# Written beside its final name, then renamed, so the altar never sees half a file
cp "$tmp/out.mp4" "$here/videos/.$2.tmp"
mv "$here/videos/.$2.tmp" "$here/videos/$2.mp4"
echo "saved videos/$2.mp4"
