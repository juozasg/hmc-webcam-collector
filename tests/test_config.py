from pathlib import Path

import pytest

from hmc_webcam_collector.config import ConfigError, load_config, parse_config

REPO = Path(__file__).resolve().parents[1]


def test_shipped_config_loads():
    cfg = load_config(REPO / "cameras.toml")
    assert len(cfg.cameras) == 6
    assert cfg.camera("juodkrante").id == 1719052425
    assert cfg.camera(1276678461).dirname == "1276678461-trassenheide"
    assert cfg.require_mount == Path("/mnt/hmc-data")


def test_duplicate_camera_rejected():
    raw = {"archive_root": "/x", "camera": [{"id": 1, "slug": "a"}, {"id": 1, "slug": "b"}]}
    with pytest.raises(ConfigError):
        parse_config(raw)


def test_bad_slug_rejected():
    with pytest.raises(ConfigError):
        parse_config({"archive_root": "/x", "camera": [{"id": 1, "slug": "Has Space"}]})


def test_empty_mount_disables_check():
    cfg = parse_config({"archive_root": "/x", "require_mount": "", "camera": [{"id": 1, "slug": "a"}]})
    assert cfg.require_mount is None
