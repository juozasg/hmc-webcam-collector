"""End-to-end collection against a fake Windy."""

import io
import json
from datetime import datetime, timezone

import pytest
from PIL import Image

from hmc_webcam_collector import archive, collect
from hmc_webcam_collector.config import parse_config
from hmc_webcam_collector.report import build_report
from hmc_webcam_collector.windy import Frame, WindyError

CAM_ID = 1719052425


def ts(*args):
    return int(datetime(*args, tzinfo=timezone.utc).timestamp())


def jpeg(size=(64, 36), color=(90, 120, 150)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


NOON = ts(2026, 12, 8, 10, 30)
EVENING = ts(2026, 12, 8, 20, 13)
MORNING_NEXT = ts(2026, 12, 9, 9, 0)


class FakeWindy:
    request_count = 0

    def __init__(self, frames, images=None, detail_error=False):
        self.frames = frames
        self.images = images or {}
        self.detail_error = detail_error
        self.fetched = []

    def detail(self, cam_id):
        if self.detail_error:
            raise WindyError("HTTP 500")
        return {
            "id": cam_id,
            "title": "Neringa: Juodkrantė",
            "pageUrl": "https://example.org/cam",
            "lastUpdate": 123,
            "viewCount": 5,
            "location": {"lat": 55.54596, "lon": 21.09948, "city": "Neringa", "country": "Lithuania"},
        }

    def hourly(self, cam_id):
        return [Frame(t, f"https://img/full/{t}.jpg") for t in self.frames]

    def image(self, url):
        self.fetched.append(url)
        t = int(url.rsplit("/", 1)[1].split(".")[0])
        data = self.images.get(t, jpeg())
        if isinstance(data, Exception):
            raise data
        return data


@pytest.fixture
def config(tmp_path):
    return parse_config(
        {
            "archive_root": str(tmp_path / "webcams"),
            "camera": [{"id": CAM_ID, "slug": "juodkrante", "note": "test"}],
        }
    )


def test_collect_sorts_day_and_night_and_is_incremental(config):
    root = config.archive_root
    cam_dir = root / f"{CAM_ID}-juodkrante"
    fake = FakeWindy([NOON, EVENING])
    result = collect.run(config, fake, now=EVENING + 600)

    assert result.ok, result.summary()
    res = result.cameras[0]
    assert (res.new_day, res.new_night) == (1, 1)
    assert (cam_dir / "2026/12/08/juodkrante_20261208T103000Z.jpg").is_file()
    assert (cam_dir / "2026/12/08/night/juodkrante_20261208T201300Z.jpg").is_file()

    # metadata lives in the archive root
    meta = json.loads((root / "cameras.json").read_text(encoding="utf-8"))
    entry = meta["cameras"][str(CAM_ID)]
    assert entry["lat"] == 55.54596 and entry["slug"] == "juodkrante"
    assert entry["image_size"] == [64, 36]
    assert entry["windy"]["title"] == "Neringa: Juodkrantė"
    assert (root / "cameras-history.jsonl").read_text(encoding="utf-8").count("\n") == 1

    rows = archive.read_index(cam_dir)
    assert [r.night for r in rows] == [False, True]
    assert rows[0].sha256 == archive.sha256(jpeg())

    # second run: only the new frame is downloaded, no new history line
    fake2 = FakeWindy([NOON, EVENING, MORNING_NEXT])
    result2 = collect.run(config, fake2, now=MORNING_NEXT + 600)
    assert result2.ok
    assert len(fake2.fetched) == 1
    assert len(archive.read_index(cam_dir)) == 3
    assert (root / "cameras-history.jsonl").read_text(encoding="utf-8").count("\n") == 1

    text = build_report(config, days=7, now=MORNING_NEXT + 600)
    assert "juodkrante" in text and "total: 3 frames" in text


def test_stale_camera_is_an_error(config):
    result = collect.run(config, FakeWindy([NOON]), now=NOON + 8 * 3600)
    assert not result.ok
    assert "stale" in result.summary()
    assert result.cameras[0].new_day == 1  # still archived


def test_bad_image_reported_and_retried(config):
    fake = FakeWindy([NOON, EVENING], images={NOON: b"<html>not an image</html>"})
    result = collect.run(config, fake, now=EVENING + 60)
    assert not result.ok and "not decodable" in result.summary()
    assert result.cameras[0].new_frames == 1
    retry = FakeWindy([NOON, EVENING])
    assert collect.run(config, retry, now=EVENING + 60).ok
    assert len(retry.fetched) == 1


def test_gives_up_after_consecutive_failures(config):
    frames = [NOON + i * 3000 for i in range(8)]
    fake = FakeWindy(frames, images={t: WindyError("HTTP 503") for t in frames})
    result = collect.run(config, fake, now=frames[-1] + 60)
    assert not result.ok
    assert len(fake.fetched) == collect.MAX_CONSECUTIVE_FAILURES


def test_size_change_is_a_warning(config):
    fake = FakeWindy([NOON, NOON + 3000], images={NOON + 3000: jpeg(size=(32, 18))})
    result = collect.run(config, fake, now=NOON + 3600)
    assert result.ok
    assert "not 64x36" in result.summary()


def test_detail_failure_without_known_position_skips_camera(config):
    result = collect.run(config, FakeWindy([NOON], detail_error=True), now=NOON + 60)
    assert not result.ok
    assert result.cameras[0].new_frames == 0


def test_missing_mount_aborts(tmp_path):
    cfg = parse_config(
        {
            "archive_root": str(tmp_path / "mnt" / "webcams"),
            "require_mount": str(tmp_path / "mnt"),
            "camera": [{"id": CAM_ID, "slug": "juodkrante"}],
        }
    )
    (tmp_path / "mnt").mkdir()
    result = collect.run(cfg, FakeWindy([NOON]), now=NOON)
    assert not result.ok and "not mounted" in result.summary()
    assert not (tmp_path / "mnt" / "webcams").exists()


def test_reclassify_moves_frames(config):
    collect.run(config, FakeWindy([NOON, EVENING]), now=EVENING + 60)
    cam_dir = config.archive_root / f"{CAM_ID}-juodkrante"
    strict = parse_config(
        {
            "archive_root": str(config.archive_root),
            "night_sun_elevation_deg": 30,  # December noon sun is ~11 deg: everything is night
            "camera": [{"id": CAM_ID, "slug": "juodkrante"}],
        }
    )
    assert collect.reclassify(strict, dry_run=True) == {"juodkrante": 1}
    assert (cam_dir / "2026/12/08/juodkrante_20261208T103000Z.jpg").exists()
    assert collect.reclassify(strict) == {"juodkrante": 1}
    assert (cam_dir / "2026/12/08/night/juodkrante_20261208T103000Z.jpg").exists()
    assert all(r.night for r in archive.read_index(cam_dir))
