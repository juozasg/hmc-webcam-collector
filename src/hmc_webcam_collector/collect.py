"""One collection run: fetch every frame Windy lists that the archive lacks."""

from __future__ import annotations

import logging
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import archive
from .archive import BadImage, IndexRow
from .config import Camera, Config
from .solar import sun_elevation_deg
from .windy import WindyClient, WindyError

log = logging.getLogger(__name__)

# Give up on a camera after this many image downloads fail in a row.
MAX_CONSECUTIVE_FAILURES = 5


@dataclass
class CameraResult:
    camera: Camera
    listed: int = 0
    new_day: int = 0
    new_night: int = 0
    new_bytes: int = 0
    latest_ts: int | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def new_frames(self) -> int:
        return self.new_day + self.new_night


@dataclass
class RunResult:
    started: str
    cameras: list[CameraResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    disk_percent: float | None = None
    disk_free_gb: float | None = None
    requests: int = 0
    seconds: float = 0.0

    @property
    def all_errors(self) -> list[str]:
        out = list(self.errors)
        for res in self.cameras:
            out += [f"{res.camera.slug}: {e}" for e in res.errors]
        return out

    @property
    def all_warnings(self) -> list[str]:
        return [f"{r.camera.slug}: {w}" for r in self.cameras for w in r.warnings]

    @property
    def ok(self) -> bool:
        return not self.all_errors

    def summary(self) -> str:
        lines = [f"hmc-webcam-collector run {self.started}: {'OK' if self.ok else 'FAILED'}", ""]
        for res in self.cameras:
            latest = (
                archive.utc(res.latest_ts).strftime("%Y-%m-%d %H:%MZ") if res.latest_ts else "-"
            )
            lines.append(
                f"{res.camera.slug:<18} +{res.new_frames:<4} "
                f"({res.new_day} day, {res.new_night} night) "
                f"{res.new_bytes / 1e6:6.1f} MB  latest {latest}"
            )
        lines.append("")
        if self.disk_percent is not None:
            lines.append(f"disk: {self.disk_percent:.0f}% used, {self.disk_free_gb:.1f} GB free")
        lines.append(f"{self.requests} requests in {self.seconds:.0f} s")
        for title, items in (("ERRORS", self.all_errors), ("warnings", self.all_warnings)):
            if items:
                lines += ["", f"{title}:"] + [f"  - {item}" for item in items]
        return "\n".join(lines)


def preflight(config: Config, result: RunResult) -> bool:
    """Checks that must pass before anything is written. False = abort."""
    if config.require_mount and not os.path.ismount(config.require_mount):
        result.errors.append(f"{config.require_mount} is not mounted; nothing written")
        return False
    try:
        config.archive_root.mkdir(parents=True, exist_ok=True)
        usage = shutil.disk_usage(config.archive_root)
    except OSError as exc:
        result.errors.append(f"archive root {config.archive_root} not usable: {exc}")
        return False
    result.disk_percent = usage.used / usage.total * 100
    result.disk_free_gb = usage.free / 1e9
    if result.disk_percent > config.disk_max_percent:
        result.errors.append(
            f"disk {result.disk_percent:.0f}% full (limit {config.disk_max_percent:.0f}%)"
        )
    return True


def collect_camera(
    config: Config,
    client: WindyClient,
    cam: Camera,
    cameras_data: dict,
    max_frames: int | None = None,
    now: float | None = None,
) -> CameraResult:
    res = CameraResult(cam)
    root = config.archive_root
    cam_dir = root / cam.dirname
    now = time.time() if now is None else now

    # 1. Metadata. A failed detail call is an error, but frames can still be
    #    collected if the position is known from an earlier run.
    try:
        detail = client.detail(cam.id)
        if archive.update_camera_metadata(root, cameras_data, cam, detail):
            res.warnings.append("camera metadata changed on Windy (see cameras-history.jsonl)")
    except WindyError as exc:
        res.errors.append(f"metadata: {exc}")
    entry = cameras_data["cameras"].get(str(cam.id), {})
    lat, lon = entry.get("lat"), entry.get("lon")
    if lat is None or lon is None:
        res.errors.append("camera position unknown, cannot sort day/night; skipped")
        return res

    # 2. Frame list.
    try:
        frames = client.hourly(cam.id)
    except WindyError as exc:
        res.errors.append(f"hourly archive: {exc}")
        return res
    res.listed = len(frames)
    if not frames:
        res.errors.append("hourly archive is empty")
        return res
    res.latest_ts = frames[-1].ts
    age_h = (now - frames[-1].ts) / 3600
    if age_h > config.stale_hours:
        res.errors.append(f"stale: newest frame on Windy is {age_h:.1f} h old")

    # 3. Download what is missing, oldest first (those expire first).
    known = {row.unix for row in archive.read_index(cam_dir)}
    missing = [f for f in frames if f.ts not in known]
    if max_frames is not None:
        missing = missing[:max_frames]
    log.info("%s: %d listed, %d to fetch", cam.slug, len(frames), len(missing))

    expected = tuple(entry["image_size"]) if entry.get("image_size") else None
    failed = bad = wrong_size = consecutive = 0
    for frame in missing:
        try:
            data = client.image(frame.url)
            width, height = archive.inspect_image(data)
        except WindyError as exc:
            failed += 1
            consecutive += 1
            log.warning("%s: %s", cam.slug, exc)
            if consecutive >= MAX_CONSECUTIVE_FAILURES:
                res.errors.append(f"{consecutive} downloads failed in a row, gave up: {exc}")
                break
            continue
        except BadImage as exc:
            bad += 1
            consecutive = 0
            log.warning("%s: frame %d: %s", cam.slug, frame.ts, exc)
            continue
        consecutive = 0

        if expected is None:
            expected = (width, height)
            entry["image_size"] = [width, height]
        elif (width, height) != expected:
            wrong_size += 1

        elevation = sun_elevation_deg(lat, lon, frame.ts)
        night = elevation < config.night_sun_elevation_deg
        rel = archive.frame_relpath(cam, frame.ts, night)
        try:
            archive.atomic_write(cam_dir / rel, data)
            archive.append_index(
                cam_dir,
                IndexRow(
                    unix=frame.ts,
                    path=rel.as_posix(),
                    bytes=len(data),
                    width=width,
                    height=height,
                    sun_elevation_deg=elevation,
                    night=night,
                    sha256=archive.sha256(data),
                ),
            )
        except OSError as exc:
            res.errors.append(f"write failed, stopped: {exc}")
            break
        res.new_bytes += len(data)
        if night:
            res.new_night += 1
        else:
            res.new_day += 1

    if failed and consecutive < MAX_CONSECUTIVE_FAILURES:
        res.errors.append(f"{failed} frame download(s) failed; will retry next run")
    if bad:
        res.errors.append(f"{bad} frame(s) were not decodable JPEGs; will retry next run")
    if wrong_size:
        res.warnings.append(
            f"{wrong_size} frame(s) not {expected[0]}x{expected[1]} (stored anyway, see frames.csv)"
        )
    return res


def run(
    config: Config,
    client: WindyClient,
    cameras: list[Camera] | None = None,
    max_frames: int | None = None,
    now: float | None = None,
) -> RunResult:
    t0 = time.monotonic()
    result = RunResult(started=archive.now_iso())
    if preflight(config, result):
        try:
            cameras_data = archive.load_cameras_file(config.archive_root)
        except (OSError, ValueError) as exc:
            result.errors.append(f"cannot read {archive.CAMERAS_FILE}: {exc}")
            cameras_data = None
        if cameras_data is not None:
            for cam in cameras or config.cameras:
                try:
                    res = collect_camera(config, client, cam, cameras_data, max_frames, now)
                except Exception as exc:  # one camera must not stop the others
                    log.exception("%s: unexpected error", cam.slug)
                    res = CameraResult(cam, errors=[f"unexpected {type(exc).__name__}: {exc}"])
                result.cameras.append(res)
                try:
                    archive.save_cameras_file(config.archive_root, cameras_data)
                except OSError as exc:
                    result.errors.append(f"cannot write {archive.CAMERAS_FILE}: {exc}")
                    break
    result.requests = client.request_count
    result.seconds = time.monotonic() - t0
    return result


def reclassify(config: Config, dry_run: bool = False) -> dict[str, int]:
    """Re-sort stored frames into day/night using the current threshold.

    Use after changing night_sun_elevation_deg. Returns moved-frame counts."""
    cameras_data = archive.load_cameras_file(config.archive_root)
    moved: dict[str, int] = {}
    for cam in config.cameras:
        entry = cameras_data["cameras"].get(str(cam.id), {})
        lat, lon = entry.get("lat"), entry.get("lon")
        cam_dir = config.archive_root / cam.dirname
        rows = archive.read_index(cam_dir)
        if lat is None or lon is None or not rows:
            continue
        count = 0
        new_rows: list[IndexRow] = []
        for row in rows:
            elevation = sun_elevation_deg(lat, lon, row.unix)
            night = elevation < config.night_sun_elevation_deg
            rel = archive.frame_relpath(cam, row.unix, night).as_posix()
            if rel != row.path and (cam_dir / row.path).exists():
                count += 1
                if not dry_run:
                    (cam_dir / rel).parent.mkdir(parents=True, exist_ok=True)
                    os.replace(cam_dir / row.path, cam_dir / rel)
                    row = IndexRow(
                        row.unix, rel, row.bytes, row.width, row.height, elevation, night, row.sha256
                    )
            new_rows.append(row)
        if count and not dry_run:
            archive.write_index(cam_dir, new_rows)
        moved[cam.slug] = count
    return moved
