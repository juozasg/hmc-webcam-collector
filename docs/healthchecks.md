# Healthchecks.io setup

[Healthchecks.io](https://healthchecks.io) emails you when the collector
reports a failure **or stops reporting at all** (VPS down, timer disabled,
network gone). The second case is the reason to use an outside service: a dead
server cannot send its own alert.

The free plan is enough (20 checks; this project needs one).

## How the collector uses it

Each `hmc-webcam collect` run sends up to two pings to `HC_PING_URL`:

| Ping | When | Body |
|---|---|---|
| `<url>/start` | run begins | empty |
| `<url>` | run finished with no errors | run summary |
| `<url>/fail` | run finished with errors, or crashed | run summary with the error list |

The summary is stored with each ping, so the Healthchecks event log is also a
run log: frames added per camera, disk use, errors and warnings.

What counts as an error (sends `/fail`):

- a Windy endpoint returns an HTTP error or an unexpected format
- a camera's newest frame on Windy is older than `stale_hours` (default 6)
- an image fails to download, or is not a decodable JPEG
- the Storage Box mount is missing, or the archive cannot be written
- the disk is fuller than `disk_max_percent` (default 90)

Warnings (frame size changed, camera metadata changed on Windy) are listed in
the summary of a successful ping but do not trigger an alert.

## 1. Create the check

1. Sign up at <https://healthchecks.io> and confirm your email address.
2. **Add Check**, then set:
   - **Name:** `hmc-webcam-collector`
   - **Schedule:** *Simple*
   - **Period:** `6 hours`
   - **Grace time:** `2 hours`
3. Save, then copy the ping URL. It looks like
   `https://hc-ping.com/1b2c3d4e-....`

Grace time is how late a ping may be before you are alerted. Two hours covers
the timer jitter and a slow run. Because the collector sends a `/start` ping,
Healthchecks also alerts if a run starts and does not finish within the grace
time.

The very first run backfills about 31 days for every camera and takes around
an hour. That fits inside the 2-hour grace time.

## 2. Give the URL to the collector

On the VPS, put the URL in `/etc/hmc-webcam-collector/collector.env`:

```
HC_PING_URL=https://hc-ping.com/1b2c3d4e-....
```

The ping URL is a secret: anyone who has it can send pings for your check.
Keep it out of `cameras.toml` and out of git.

## 3. Check the notification settings

- **Integrations → Email** is created automatically for your account address.
  Open it and confirm both "down" and "up" notifications are on.
- Open the check and confirm the email integration is switched on for it.
- Optional: **Account → Email Reports** can send a monthly or weekly summary
  of all checks. This is separate from the collector's own weekly archive
  report (see `docs/vps-setup.md`, step 7).

Healthchecks emails once when a check goes down and once when it recovers. It
does not repeat the alert every 6 hours while the problem lasts.

## 4. Test it

Run a tiny collection by hand and watch the check's event log:

```
sudo systemd-run --wait --pty \
  --property=EnvironmentFile=/etc/hmc-webcam-collector/collector.env \
  /opt/hmc-webcam-collector/.venv/bin/hmc-webcam \
  -c /etc/hmc-webcam-collector/cameras.toml collect --camera juodkrante --max-frames 2
```

You should see a `start` event followed by a `success` event with the summary
in its body. The check turns green ("up").

To test the alert email, send a failure by hand, then a success to clear it:

```
curl -fsS -m 10 --data-raw "manual test" "$HC_PING_URL/fail"
curl -fsS -m 10 "$HC_PING_URL"
```

(`source /etc/hmc-webcam-collector/collector.env` first, as root, to set
`$HC_PING_URL` in your shell.)

## Running without Healthchecks

Leave `HC_PING_URL` empty or unset. The collector still exits with status 1
on errors, so `systemctl status hmc-webcam-collector` and
`journalctl -u hmc-webcam-collector` show failures, but nothing emails you.
