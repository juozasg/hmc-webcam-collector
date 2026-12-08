"""Client for the JSON endpoints windy.com itself uses for webcams.

These endpoints are unofficial and undocumented. They need no API key, but
they can change without notice, so every response is shape-checked and any
surprise is raised as WindyError rather than silently ignored.

    detail : GET /webcams/v2.0/detail/{id}?imageSize=full&lang=en
    hourly : GET /webcams/v2.0/archive/hourly/{id}
             -> ~31 days of frames (one per ~50 min), thumbnail URLs.
             Replacing /thumbnail/ with /full/ gives the full-size frame.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import requests

BASE_URL = "https://node.windy.com"
RETRY_STATUSES = {429, 500, 502, 503, 504}


class WindyError(Exception):
    pass


@dataclass(frozen=True)
class Frame:
    ts: int  # unix seconds, UTC
    url: str  # full-size image URL


def full_size_url(url: str) -> str:
    if "/thumbnail/" not in url:
        raise WindyError(f"unexpected image URL shape (no /thumbnail/): {url}")
    return url.replace("/thumbnail/", "/full/", 1)


def parse_hourly(payload: object) -> list[Frame]:
    if not isinstance(payload, list):
        raise WindyError(f"hourly archive: expected a list, got {type(payload).__name__}")
    frames: dict[int, Frame] = {}
    for item in payload:
        try:
            ts_ms = item["timestamp"]
            url = item["url"]
        except (KeyError, TypeError) as exc:
            raise WindyError(f"hourly archive: unexpected entry {item!r}") from exc
        if not isinstance(ts_ms, (int, float)) or not isinstance(url, str):
            raise WindyError(f"hourly archive: unexpected entry {item!r}")
        ts = int(ts_ms) // 1000
        frames[ts] = Frame(ts, full_size_url(url))
    return [frames[k] for k in sorted(frames)]


class WindyClient:
    def __init__(
        self,
        user_agent: str,
        headers: dict[str, str] | None = None,
        delay_s: float = 0.5,
        timeout_s: float = 30.0,
        max_attempts: int = 4,
        session: requests.Session | None = None,
        sleep=time.sleep,
    ):
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": user_agent, **(headers or {})})
        self.delay_s = delay_s
        self.timeout_s = timeout_s
        self.max_attempts = max_attempts
        self._sleep = sleep
        self._last_request = 0.0
        self.request_count = 0

    def _throttle(self) -> None:
        wait = self._last_request + self.delay_s - time.monotonic()
        if wait > 0:
            self._sleep(wait)
        self._last_request = time.monotonic()

    def _get(self, url: str) -> requests.Response:
        last_error = "no attempt made"
        for attempt in range(1, self.max_attempts + 1):
            self._throttle()
            self.request_count += 1
            try:
                resp = self.session.get(url, timeout=self.timeout_s)
            except requests.RequestException as exc:
                last_error = f"{type(exc).__name__}: {exc}"
            else:
                if resp.status_code == 200:
                    return resp
                last_error = f"HTTP {resp.status_code}"
                if resp.status_code not in RETRY_STATUSES:
                    break
                retry_after = resp.headers.get("Retry-After", "")
                if retry_after.isdigit():
                    self._sleep(min(int(retry_after), 300))
            if attempt < self.max_attempts:
                self._sleep(min(2**attempt * 5, 120))  # 10 s, 20 s, 40 s
        raise WindyError(f"GET {url} failed: {last_error}")

    def _get_json(self, url: str) -> object:
        resp = self._get(url)
        try:
            return resp.json()
        except ValueError as exc:
            raise WindyError(f"GET {url}: response is not JSON") from exc

    def detail(self, cam_id: int) -> dict:
        data = self._get_json(f"{BASE_URL}/webcams/v2.0/detail/{cam_id}?imageSize=full&lang=en")
        if not isinstance(data, dict) or data.get("id") != cam_id:
            raise WindyError(f"detail {cam_id}: unexpected response shape")
        return data

    def hourly(self, cam_id: int) -> list[Frame]:
        return parse_hourly(self._get_json(f"{BASE_URL}/webcams/v2.0/archive/hourly/{cam_id}"))

    def image(self, url: str) -> bytes:
        return self._get(url).content
