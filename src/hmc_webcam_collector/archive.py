"""Archive layout on disk.

    <archive_root>/
        cameras.json                 metadata for every camera (latest)
        cameras-history.jsonl        one line per metadata change
        <id>-<slug>/
            frames.csv               index of every stored frame
            YYYY/MM/DD/<slug>_<YYYYMMDD>T<HHMMSS>Z.jpg         daylight frames
            YYYY/MM/DD/night/<slug>_<YYYYMMDD>T<HHMMSS>Z.jpg   night frames

All dates and times are UTC.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from .config import Camera

CAMERAS_FILE = "cameras.json"
HISTORY_FILE = "cameras-history.jsonl"
INDEX_FILE = "frames.csv"
INDEX_FIELDS = [
    "timestamp_utc",
    "unix",
    "path",
    "bytes",
    "width",
    "height",
    "sun_elevation_deg",
    "night",
    "sha256",
]
# Fields of Windy's detail response that change all the time and say nothing
# about the camera itself. Kept out of change detection.
VOLATILE_FIELDS = {"lastUpdate", "lastDaylight", "viewCount", "views", "promotion"}


class BadImage(Exception):
    pass


@dataclass(frozen=True)
class IndexRow:
    unix: int
    path: str
    bytes: int
    width: int
    height: int
    sun_elevation_deg: float
    night: bool
    sha256: str

    @property
    def timestamp_utc(self) -> str:
        return utc(self.unix).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def frame_relpath(cam: Camera, ts: int, night: bool) -> Path:
    """Path of a frame relative to the camera folder."""
    dt = utc(ts)
    day = Path(f"{dt:%Y}") / f"{dt:%m}" / f"{dt:%d}"
    name = f"{cam.slug}_{dt:%Y%m%dT%H%M%SZ}.jpg"
    return day / "night" / name if night else day / name


def inspect_image(data: bytes) -> tuple[int, int]:
    """Decode fully and return (width, height). Raises BadImage."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format != "JPEG":
                raise BadImage(f"not a JPEG ({img.format})")
            img.load()
            return img.size
    except BadImage:
        raise
    except Exception as exc:  # Pillow raises many types on corrupt data
        raise BadImage(f"cannot decode image: {exc}") from exc


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- per-camera frame index -------------------------------------------------


def read_index(cam_dir: Path) -> list[IndexRow]:
    path = cam_dir / INDEX_FILE
    if not path.exists():
        return []
    rows: dict[int, IndexRow] = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for rec in csv.DictReader(fh):
            try:
                row = IndexRow(
                    unix=int(rec["unix"]),
                    path=rec["path"],
                    bytes=int(rec["bytes"]),
                    width=int(rec["width"]),
                    height=int(rec["height"]),
                    sun_elevation_deg=float(rec["sun_elevation_deg"]),
                    night=rec["night"] == "1",
                    sha256=rec["sha256"],
                )
            except (KeyError, ValueError, TypeError):
                continue  # a torn last line after a crash; the frame is re-fetched
            rows[row.unix] = row
    return [rows[k] for k in sorted(rows)]


def _row_values(row: IndexRow) -> list:
    return [
        row.timestamp_utc,
        row.unix,
        row.path,
        row.bytes,
        row.width,
        row.height,
        f"{row.sun_elevation_deg:.2f}",
        "1" if row.night else "0",
        row.sha256,
    ]


def append_index(cam_dir: Path, row: IndexRow) -> None:
    path = cam_dir / INDEX_FILE
    cam_dir.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        if new:
            writer.writerow(INDEX_FIELDS)
        writer.writerow(_row_values(row))


def write_index(cam_dir: Path, rows: list[IndexRow]) -> None:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(INDEX_FIELDS)
    for row in sorted(rows, key=lambda r: r.unix):
        writer.writerow(_row_values(row))
    atomic_write(cam_dir / INDEX_FILE, buf.getvalue().encode("utf-8"))


# --- camera metadata in the archive root -----------------------------------


def load_cameras_file(root: Path) -> dict:
    path = root / CAMERAS_FILE
    if not path.exists():
        return {"cameras": {}}
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    data.setdefault("cameras", {})
    return data


def save_cameras_file(root: Path, data: dict) -> None:
    data["updated"] = now_iso()
    text = json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    atomic_write(root / CAMERAS_FILE, text.encode("utf-8"))


def stable_detail(detail: dict) -> dict:
    return {k: v for k, v in detail.items() if k not in VOLATILE_FIELDS}


def update_camera_metadata(root: Path, data: dict, cam: Camera, detail: dict) -> bool:
    """Merge a fresh Windy detail response into `data`. Returns True if the
    camera's stable metadata changed (also logged to cameras-history.jsonl)."""
    key = str(cam.id)
    entry = data["cameras"].get(key, {})
    old_stable = stable_detail(entry.get("windy", {}))
    new_stable = stable_detail(detail)
    changed = bool(entry) and old_stable != new_stable

    location = detail.get("location") or {}
    entry.update(
        {
            "id": cam.id,
            "slug": cam.slug,
            "dir": cam.dirname,
            "note": cam.note,
            "title": detail.get("title"),
            "lat": location.get("lat"),
            "lon": location.get("lon"),
            "city": location.get("city"),
            "country": location.get("country"),
            "source_page": detail.get("pageUrl"),
            "windy_page": f"https://www.windy.com/webcams/{cam.id}",
            "last_checked": now_iso(),
            "windy": detail,
        }
    )
    entry.setdefault("first_seen", now_iso())
    data["cameras"][key] = entry

    if changed or not old_stable:
        record = {"time": now_iso(), "id": cam.id, "slug": cam.slug, "windy": new_stable}
        root.mkdir(parents=True, exist_ok=True)
        with open(root / HISTORY_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    return changed
