#!/usr/bin/env bash
# Build a timelapse MP4 from one camera's daylight frames.
# Night frames (the night/ subfolders) are never included.
#
# Usage:
#   scripts/timelapse.sh CAMERA_DIR [FROM [TO]]
#
#   CAMERA_DIR  e.g. /mnt/hmc-data/webcams/1719052425-juodkrante
#   FROM, TO    inclusive UTC dates, YYYY-MM-DD (default: everything)
#
# Environment:
#   FPS=12      frames per second of the video
#   CRF=20      x264 quality (lower = better, bigger)
#   OUT=...     output file (default: <CAMERA_DIR>/timelapse/<name>_<from>_<to>.mp4)
#
# Examples:
#   scripts/timelapse.sh /mnt/hmc-data/webcams/1719052425-juodkrante
#   FPS=24 scripts/timelapse.sh /mnt/hmc-data/webcams/1497751860-hel 2026-12-01 2026-12-07
set -euo pipefail

if [[ $# -lt 1 || $# -gt 3 ]]; then
    sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
fi

cam_dir="${1%/}"
from="${2:-0000-00-00}"
to="${3:-9999-99-99}"
fps="${FPS:-12}"
crf="${CRF:-20}"

[[ -d "$cam_dir" ]] || { echo "not a directory: $cam_dir" >&2; exit 1; }
command -v ffmpeg >/dev/null || { echo "ffmpeg is not installed" >&2; exit 1; }
cam_dir="$(cd "$cam_dir" && pwd)"
name="$(basename "$cam_dir")"

list="$(mktemp)"
trap 'rm -f "$list"' EXIT

# Frames are <cam_dir>/YYYY/MM/DD/<slug>_<stamp>.jpg ; night ones sit one level
# deeper in .../DD/night/, so matching exactly four levels skips them.
count=0
first="" last=""
while IFS= read -r f; do
    rel="${f#"$cam_dir"/}"
    day="${rel:0:4}-${rel:5:2}-${rel:8:2}"
    [[ "$day" < "$from" || "$day" > "$to" ]] && continue
    printf "file '%s'\nduration %s\n" "${f//\'/\'\\\'\'}" "$(awk "BEGIN{print 1/$fps}")" >>"$list"
    [[ -z "$first" ]] && first="$day"
    last="$day"
    count=$((count + 1))
done < <(find "$cam_dir" -mindepth 4 -maxdepth 4 -type f -name '*.jpg' \
    -path "$cam_dir/[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9][0-9]/*" | sort)

if [[ $count -eq 0 ]]; then
    echo "no daylight frames in $cam_dir between $from and $to" >&2
    exit 1
fi

out="${OUT:-$cam_dir/timelapse/${name}_${first}_${last}.mp4}"
mkdir -p "$(dirname "$out")"

# Even dimensions are required by yuv420p; frames of another size are fitted.
vf="scale=trunc(iw/2)*2:trunc(ih/2)*2"

echo "$count daylight frames, $first to $last, ${fps} fps -> $out"
ffmpeg -hide_banner -loglevel warning -stats -y \
    -f concat -safe 0 -i "$list" \
    -vf "$vf" -r "$fps" -c:v libx264 -crf "$crf" -preset medium \
    -pix_fmt yuv420p -movflags +faststart "$out"
echo "done: $out"
