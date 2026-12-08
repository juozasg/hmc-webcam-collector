# VPS setup

These steps install the collector on a Debian or Ubuntu VPS, with the archive
on a Hetzner Storage Box that is already mounted at `/mnt/hmc-data`. Run them
as root (or prefix with `sudo`).

Paths used throughout:

| What | Where |
|---|---|
| Code | `/opt/hmc-webcam-collector` |
| Config | `/etc/hmc-webcam-collector/cameras.toml` |
| Secrets | `/etc/hmc-webcam-collector/collector.env` |
| Archive | `/mnt/hmc-data/webcams` |

## 1. Install the tools

```
apt update
apt install -y git ffmpeg curl
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Open a new shell (or `source ~/.local/bin/env`) so that `uv` is on the PATH.
`ffmpeg` is only needed for the timelapse scripts.

## 2. Get the code

```
git clone https://github.com/juozasg/hmc-webcam-collector.git /opt/hmc-webcam-collector
cd /opt/hmc-webcam-collector
uv sync --no-dev
```

`uv sync` creates `/opt/hmc-webcam-collector/.venv` with the `hmc-webcam`
command inside it. Check it:

```
.venv/bin/hmc-webcam --version
```

## 3. Configure

```
mkdir -p /etc/hmc-webcam-collector
cp cameras.toml /etc/hmc-webcam-collector/cameras.toml
cp deploy/collector.env.example /etc/hmc-webcam-collector/collector.env
chmod 600 /etc/hmc-webcam-collector/collector.env
```

Edit `/etc/hmc-webcam-collector/cameras.toml`:

- `archive_root`: where frames go (default `/mnt/hmc-data/webcams`).
- `require_mount`: the Storage Box mount point (default `/mnt/hmc-data`). The
  collector refuses to write if this is not a mounted filesystem, so a dropped
  mount cannot fill the VPS disk.
- `[[camera]]` blocks: `id` is the number in the windy.com webcam URL, `slug`
  is your short folder name.

Confirm the mount is real before going on:

```
findmnt /mnt/hmc-data
```

## 4. Test the Windy endpoints from the VPS

```
.venv/bin/hmc-webcam -c /etc/hmc-webcam-collector/cameras.toml probe
```

This writes nothing. It should print one `OK` line per camera with the frame
count, date range and image size (1920x1080 for most; Trassenheide is 640x480
at the source).

If every line is `FAIL ... HTTP 403`, Windy is refusing requests that do not
come from its own site. Uncomment the `headers = { Origin = ..., Referer = ... }`
line in the `[http]` section of `cameras.toml` and probe again. If it still
fails, stop here: the unofficial endpoints are not usable from this server.

## 5. Small test collection

```
.venv/bin/hmc-webcam -v -c /etc/hmc-webcam-collector/cameras.toml \
    collect --camera juodkrante --max-frames 5 --no-ping
ls -R /mnt/hmc-data/webcams | head -30
cat /mnt/hmc-data/webcams/cameras.json | head -30
```

You should see `cameras.json` and `cameras-history.jsonl` in the archive
root, and a `1719052425-juodkrante/` folder with `frames.csv` and dated
subfolders. December night frames land in `.../DD/night/`.

## 6. Healthchecks alerts

Follow [healthchecks.md](healthchecks.md), then put the ping URL in
`/etc/hmc-webcam-collector/collector.env` as `HC_PING_URL=...`.

## 7. Weekly report email (optional)

The report is sent with plain SMTP. With Gmail:

1. Turn on 2-step verification for the Google account.
2. Create an app password at <https://myaccount.google.com/apppasswords>.
3. Fill in `collector.env`:

```
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=you@gmail.com
SMTP_PASSWORD=the-16-character-app-password
MAIL_FROM=you@gmail.com
MAIL_TO=you@gmail.com
```

Test it (the `set -a` lines load the env file into the shell):

```
set -a; . /etc/hmc-webcam-collector/collector.env; set +a
.venv/bin/hmc-webcam -c /etc/hmc-webcam-collector/cameras.toml report --days 7 --email
```

Hetzner blocks outgoing port 25 on new servers, but 587 and 465 are open.

## 8. Install the timers

```
cp deploy/systemd/hmc-webcam-*.service deploy/systemd/hmc-webcam-*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now hmc-webcam-collector.timer
systemctl enable --now hmc-webcam-report.timer     # skip if you skipped step 7
systemctl list-timers 'hmc-webcam-*'
```

The collector runs at 00:20, 06:20, 12:20 and 18:20 server time (plus up to
10 minutes of jitter). The report goes out on Mondays at 07:30.

If your mount point is not `/mnt/hmc-data`, change `RequiresMountsFor=` in
both `.service` files before copying them.

## 9. First full run (backfill)

Start the first run now instead of waiting for the timer:

```
systemctl start --no-block hmc-webcam-collector.service
journalctl -u hmc-webcam-collector -f
```

Windy's hourly archive holds about 31 days, so the first run downloads up to
~744 frames per camera. With six cameras and the default 0.5 s delay that is
about an hour. Later runs fetch 7 or 8 new frames per camera and take under a
minute.

Because each run looks at the whole 31-day list, the VPS can be down for
weeks and the next run still fills the gap. Frames older than 31 days are gone
from Windy for good.

## Day-to-day

| Task | Command |
|---|---|
| Last run's output | `journalctl -u hmc-webcam-collector -n 40` |
| Next scheduled runs | `systemctl list-timers 'hmc-webcam-*'` |
| Run now | `systemctl start hmc-webcam-collector` |
| Archive summary | `.venv/bin/hmc-webcam -c /etc/hmc-webcam-collector/cameras.toml report` |
| Pause collection | `systemctl disable --now hmc-webcam-collector.timer` |

### Add a camera

Add a `[[camera]]` block to `/etc/hmc-webcam-collector/cameras.toml`, then run
`probe --camera <slug>`. The next collection backfills its 31 days.

Do not change the `slug` of a camera that already has frames: the folder and
file names contain it.

### Update the code

```
cd /opt/hmc-webcam-collector
git pull
uv sync --no-dev
```

If `deploy/systemd/` changed, copy the unit files again and run
`systemctl daemon-reload`.

### Change the day/night threshold

Edit `night_sun_elevation_deg` in `cameras.toml`, then re-sort the frames
already stored:

```
.venv/bin/hmc-webcam -c /etc/hmc-webcam-collector/cameras.toml reclassify --dry-run
.venv/bin/hmc-webcam -c /etc/hmc-webcam-collector/cameras.toml reclassify
```

### Make a timelapse

The scripts are run by hand and use daylight frames only:

```
cd /opt/hmc-webcam-collector
scripts/timelapse.sh /mnt/hmc-data/webcams/1719052425-juodkrante 2026-12-01 2026-12-07
FPS=24 scripts/timelapse-all.sh /mnt/hmc-data/webcams
```

Videos are written to `<camera folder>/timelapse/`. Dates are UTC and
inclusive; leave them out to use every frame.

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `... is not mounted; nothing written` | The Storage Box mount dropped. `mount -a`, then `findmnt /mnt/hmc-data`. |
| `HTTP 403` on every request | Windy refuses the server. Try the `headers` line in `cameras.toml` (step 4). |
| `unexpected response shape` / `unexpected entry` | Windy changed its endpoints. The collector needs updating; frames stay on Windy for 31 days, so there is time. |
| `stale: newest frame on Windy is N h old` | The camera itself is offline, or Windy stopped polling it. Nothing to fix on the VPS. Raise `stale_hours` if a camera is often down overnight. |
| `another collect run is in progress` | A manual run overlapped the timer. Harmless. |
| Healthchecks says "down" but the log looks fine | Open the last ping's body on healthchecks.io: it holds the error list. |
