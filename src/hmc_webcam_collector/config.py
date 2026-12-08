"""Load and validate cameras.toml."""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_USER_AGENT = (
    "hmc-webcam-collector/0.1 (research archive; "
    "+https://github.com/juozasg/hmc-webcam-collector)"
)
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Camera:
    id: int
    slug: str
    note: str = ""

    @property
    def dirname(self) -> str:
        return f"{self.id}-{self.slug}"


@dataclass(frozen=True)
class Config:
    archive_root: Path
    cameras: tuple[Camera, ...]
    require_mount: Path | None = None
    night_sun_elevation_deg: float = -3.0
    stale_hours: float = 6.0
    disk_max_percent: float = 90.0
    request_delay_s: float = 0.5
    timeout_s: float = 30.0
    user_agent: str = DEFAULT_USER_AGENT
    headers: dict[str, str] = field(default_factory=dict)

    def camera(self, key: str | int) -> Camera:
        """Find a camera by id, slug or folder name."""
        key = str(key)
        for cam in self.cameras:
            if key in (str(cam.id), cam.slug, cam.dirname):
                return cam
        raise ConfigError(f"no camera '{key}' in config")


def default_config_path() -> Path:
    return Path(os.environ.get("HMC_WEBCAM_CONFIG", "cameras.toml"))


def load_config(path: Path | str | None = None) -> Config:
    path = Path(path) if path else default_config_path()
    try:
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
    except FileNotFoundError as exc:
        raise ConfigError(f"config file not found: {path}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    return parse_config(raw)


def parse_config(raw: dict) -> Config:
    if "archive_root" not in raw:
        raise ConfigError("archive_root is required")

    cameras: list[Camera] = []
    seen_ids: set[int] = set()
    seen_slugs: set[str] = set()
    for item in raw.get("camera", []):
        try:
            cam = Camera(int(item["id"]), str(item["slug"]), str(item.get("note", "")))
        except (KeyError, ValueError, TypeError) as exc:
            raise ConfigError(f"bad [[camera]] entry {item!r}: {exc}") from exc
        if not _SLUG_RE.match(cam.slug):
            raise ConfigError(
                f"camera {cam.id}: slug '{cam.slug}' must be lowercase letters, digits and dashes"
            )
        if cam.id in seen_ids or cam.slug in seen_slugs:
            raise ConfigError(f"camera {cam.id} / '{cam.slug}' is listed twice")
        seen_ids.add(cam.id)
        seen_slugs.add(cam.slug)
        cameras.append(cam)
    if not cameras:
        raise ConfigError("no [[camera]] entries in config")

    http = raw.get("http", {})
    mount = raw.get("require_mount") or None
    return Config(
        archive_root=Path(raw["archive_root"]),
        cameras=tuple(cameras),
        require_mount=Path(mount) if mount else None,
        night_sun_elevation_deg=float(raw.get("night_sun_elevation_deg", -3.0)),
        stale_hours=float(raw.get("stale_hours", 6)),
        disk_max_percent=float(raw.get("disk_max_percent", 90)),
        request_delay_s=float(http.get("request_delay_s", 0.5)),
        timeout_s=float(http.get("timeout_s", 30)),
        user_agent=str(http.get("user_agent", DEFAULT_USER_AGENT)),
        headers={str(k): str(v) for k, v in http.get("headers", {}).items()},
    )
