# hmc-webcam-collector

Archives full-size frames from Windy.com webcams, for coastal research on
Baltic beaches. It runs on a small VPS every 6 hours, keeps every frame Windy
has (one per ~50 minutes), and emails you if something breaks.

## What it does

- Reads Windy's **hourly archive** for each camera: about 31 days of frames,
  one every ~50 minutes, at the camera's full size (1920x1080 for most).
- Downloads only the frames the archive does not have yet, so runs are
  incremental and a missed week is backfilled automatically.
- Sorts **night frames into a `night/` subfolder**, using the sun's elevation
  at the camera position and frame time.
- Keeps **camera metadata in the archive root** (`cameras.json`), and logs any
  change Windy makes to it.
- Reports to [Healthchecks.io](https://healthchecks.io) after every run and
  can email a weekly summary.
- Includes ffmpeg scripts to build daylight-only timelapse videos by hand.

## Cameras

Configured in [`cameras.toml`](cameras.toml):

| Windy id | Slug | Place |
|---|---|---|
| 1719052425 | `juodkrante` | Neringa: Juodkrantė, Lithuania |
| 1497751860 | `hel` | Hel beach, Poland |
| 1761614853 | `jastrzebia-gora` | Jastrzębia Góra, Poland |
| 1530806889 | `bialogora` | Białogóra, Poland |
| 1732625767 | `bansin` | Heringsdorf / Bansin, Usedom, Germany |
| 1276678461 | `trassenheide` | Trassenheide beach, Usedom, Germany (640x480) |

## Archive layout

```
/mnt/hmc-data/webcams/
    cameras.json                    metadata for every camera (latest)
    cameras-history.jsonl           one line each time Windy's metadata changes
    1719052425-juodkrante/
        frames.csv                  index: time, path, size, sun elevation, night flag, sha256
        2026/12/08/
            juodkrante_20261208T091421Z.jpg        daylight frames
            night/
                juodkrante_20261208T201316Z.jpg    night frames
        timelapse/                  videos made by scripts/timelapse.sh
```

All dates, folder names and file names are **UTC**.

`cameras.json` holds, per camera: id, slug, folder, title, latitude and
longitude, city, country, the provider's page, the frame size first seen, and
Windy's full detail response.

## Day and night

A frame is "night" when the sun is below `night_sun_elevation_deg` (default
-3 degrees) at the camera. This is computed, not measured from the picture, so
a floodlit beach at midnight is still "night" and a pitch-dark storm at noon
is still "day". The sun elevation of every frame is stored in `frames.csv`.
After changing the threshold, `hmc-webcam reclassify` re-sorts stored frames.

## Commands

```
hmc-webcam -c cameras.toml probe         # test Windy from this machine, write nothing
hmc-webcam -c cameras.toml collect       # fetch new frames
hmc-webcam -c cameras.toml report        # archive summary (add --email to send it)
hmc-webcam -c cameras.toml reclassify    # re-sort day/night after a threshold change
scripts/timelapse.sh CAMERA_DIR [FROM [TO]]       # daylight timelapse for one camera
scripts/timelapse-all.sh ARCHIVE_ROOT [FROM [TO]] # ... for every camera
```

## Setup

- [VPS setup](docs/vps-setup.md): install, configure, systemd timers, first run.
- [Healthchecks.io setup](docs/healthchecks.md): failure and silence alerts by email.

For local development:

```
uv sync
uv run pytest
```

## Things to know

- **Unofficial endpoints.** The collector uses the same JSON endpoints as the
  windy.com website (`node.windy.com/webcams/...`). They need no key but are
  undocumented and can change or be closed at any time. The collector checks
  the shape of every response and fails loudly if it changes. Windy's official
  [Webcams API](https://api.windy.com/webcams) is the supported route; its
  free tier serves small images only.
- **Ask first.** The images belong to the camera operators (linked as
  `source_page` in `cameras.json`). For anything beyond a private research
  archive, such as publishing frames, get permission from Windy and the
  operator.
- **Be gentle.** Requests are spaced 0.5 s apart by default and send an
  identifying User-Agent. Please keep it that way.
- **31 days is the limit.** Frames older than that are gone from Windy's
  hourly archive. Only frames collected in time are kept.
- **Storage.** About 3 to 4 MB per camera per day at 1920x1080, so six cameras
  need roughly 7 GB a year.
