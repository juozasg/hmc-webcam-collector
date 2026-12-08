"""hmc-webcam: archive Windy.com webcam frames.

Commands:
  collect     fetch all frames Windy lists that the archive does not have yet
  probe       test the Windy endpoints from this machine, write nothing
  report      print (or email) a summary of the archive
  reclassify  re-sort stored frames into day/night after a threshold change
"""

from __future__ import annotations

import argparse
import fcntl
import logging
import sys
import tempfile
from pathlib import Path

from . import __version__, archive, collect, notify, report
from .config import Config, ConfigError, load_config
from .windy import WindyClient, WindyError


def make_client(config: Config) -> WindyClient:
    return WindyClient(
        user_agent=config.user_agent,
        headers=config.headers,
        delay_s=config.request_delay_s,
        timeout_s=config.timeout_s,
    )


def cmd_collect(config: Config, args: argparse.Namespace) -> int:
    lock = open(Path(tempfile.gettempdir()) / "hmc-webcam-collector.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another collect run is in progress; exiting", file=sys.stderr)
        return 0

    ping = not args.no_ping
    if ping:
        notify.ping_healthchecks("start")
    cameras = [config.camera(c) for c in args.camera] if args.camera else None
    result = collect.run(config, make_client(config), cameras, args.max_frames)
    summary = result.summary()
    print(summary)
    if ping:
        notify.ping_healthchecks("" if result.ok else "fail", summary)
    return 0 if result.ok else 1


def cmd_probe(config: Config, args: argparse.Namespace) -> int:
    client = make_client(config)
    cameras = [config.camera(c) for c in args.camera] if args.camera else config.cameras
    failures = 0
    for cam in cameras:
        try:
            detail = client.detail(cam.id)
            frames = client.hourly(cam.id)
            width, height = archive.inspect_image(client.image(frames[-1].url))
            print(
                f"OK   {cam.slug:<18} {detail.get('title')!r}: {len(frames)} frames, "
                f"{archive.utc(frames[0].ts):%Y-%m-%d} to {archive.utc(frames[-1].ts):%Y-%m-%d %H:%MZ}, "
                f"{width}x{height}"
            )
        except (WindyError, archive.BadImage, IndexError) as exc:
            failures += 1
            print(f"FAIL {cam.slug:<18} {exc}")
    return 1 if failures else 0


def cmd_report(config: Config, args: argparse.Namespace) -> int:
    text = report.build_report(config, args.days)
    print(text)
    if args.email:
        notify.send_email(f"Webcam archive report ({args.days} days)", text)
        print("\nemail sent", file=sys.stderr)
    return 0


def cmd_reclassify(config: Config, args: argparse.Namespace) -> int:
    moved = collect.reclassify(config, dry_run=args.dry_run)
    verb = "would move" if args.dry_run else "moved"
    for slug, count in moved.items():
        print(f"{slug:<18} {verb} {count} frame(s)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hmc-webcam", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "-c", "--config", help="path to cameras.toml (default: $HMC_WEBCAM_CONFIG or ./cameras.toml)"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="log progress to stderr")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("collect", help="fetch new frames into the archive")
    p.add_argument("--camera", action="append", help="only this camera (id or slug); repeatable")
    p.add_argument("--max-frames", type=int, help="at most N new frames per camera (for testing)")
    p.add_argument("--no-ping", action="store_true", help="do not ping Healthchecks")
    p.set_defaults(func=cmd_collect)

    p = sub.add_parser("probe", help="test the Windy endpoints, write nothing")
    p.add_argument("--camera", action="append", help="only this camera (id or slug); repeatable")
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("report", help="summarise the archive")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--email", action="store_true", help="also send it by email (SMTP_* env vars)")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("reclassify", help="re-sort frames into day/night")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_reclassify)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stderr,
    )
    try:
        config = load_config(args.config)
        return args.func(config, args)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # make sure a crash still reaches Healthchecks
        logging.exception("unhandled error")
        if args.command == "collect" and not args.no_ping:
            notify.ping_healthchecks("fail", f"crashed: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
