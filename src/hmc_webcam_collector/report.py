"""Plain-text archive report (for the weekly email)."""

from __future__ import annotations

import shutil
import time

from . import archive
from .config import Config

# Windy keeps one frame per ~50 min; anything longer than this is a gap.
GAP_MINUTES = 70


def build_report(config: Config, days: int = 7, now: float | None = None) -> str:
    now = time.time() if now is None else now
    since = now - days * 86400
    lines = [
        f"hmc-webcam-collector report, last {days} days (to {archive.utc(now):%Y-%m-%d %H:%MZ})",
        f"archive: {config.archive_root}",
        "",
        f"{'camera':<18}{'frames':>7}{'day':>6}{'night':>6}{'gaps':>6}{'max gap':>9}"
        f"{'MB':>8}  {'latest frame':<17}{'all-time':>9}{'GB':>7}",
    ]
    total_frames = total_bytes = 0
    for cam in config.cameras:
        rows = archive.read_index(config.archive_root / cam.dirname)
        recent = [r for r in rows if r.unix >= since]
        gaps = [(b.unix - a.unix) / 60 for a, b in zip(recent, recent[1:])]
        long_gaps = [g for g in gaps if g > GAP_MINUTES]
        all_bytes = sum(r.bytes for r in rows)
        total_frames += len(rows)
        total_bytes += all_bytes
        latest = f"{archive.utc(rows[-1].unix):%Y-%m-%d %H:%MZ}" if rows else "-"
        max_gap = f"{max(gaps) / 60:.1f} h" if gaps else "-"
        lines.append(
            f"{cam.slug:<18}{len(recent):>7}{sum(not r.night for r in recent):>6}"
            f"{sum(r.night for r in recent):>6}{len(long_gaps):>6}{max_gap:>9}"
            f"{sum(r.bytes for r in recent) / 1e6:>8.1f}  {latest:<17}"
            f"{len(rows):>9}{all_bytes / 1e9:>7.2f}"
        )
    lines += ["", f"total: {total_frames} frames, {total_bytes / 1e9:.2f} GB"]
    try:
        usage = shutil.disk_usage(config.archive_root)
        lines.append(
            f"disk: {usage.used / usage.total * 100:.0f}% used, {usage.free / 1e9:.1f} GB free"
        )
    except OSError as exc:
        lines.append(f"disk: cannot read ({exc})")
    lines += ["", f"gaps = spacing between frames over {GAP_MINUTES} min"]
    return "\n".join(lines)
