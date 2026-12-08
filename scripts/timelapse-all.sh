#!/usr/bin/env bash
# Build a daylight timelapse for every camera in the archive.
#
# Usage:
#   scripts/timelapse-all.sh ARCHIVE_ROOT [FROM [TO]]
#
#   ARCHIVE_ROOT  e.g. /mnt/hmc-data/webcams
#   FROM, TO      inclusive UTC dates, YYYY-MM-DD (default: everything)
#
# FPS and CRF are passed through to timelapse.sh.
#
# Example (last week of November):
#   scripts/timelapse-all.sh /mnt/hmc-data/webcams 2026-11-24 2026-11-30
set -uo pipefail

if [[ $# -lt 1 || $# -gt 3 ]]; then
    sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'
    exit 2
fi

root="${1%/}"
shift
here="$(cd "$(dirname "$0")" && pwd)"
failed=0

for cam_dir in "$root"/[0-9]*-*/; do
    [[ -d "$cam_dir" ]] || continue
    echo "== $(basename "$cam_dir")"
    "$here/timelapse.sh" "$cam_dir" "$@" || failed=$((failed + 1))
done

[[ $failed -eq 0 ]] || { echo "$failed camera(s) produced no video" >&2; exit 1; }
