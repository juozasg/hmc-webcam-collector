import pytest

from hmc_webcam_collector.windy import WindyClient, WindyError, full_size_url, parse_hourly

THUMB = "https://imgproxy.windy.com/_/thumbnail/plain/month/1719052425/original/1794489676.jpg"


class FakeResponse:
    def __init__(self, status=200, json_data=None, content=b"", headers=None):
        self.status_code = status
        self._json = json_data
        self.content = content
        self.headers = headers or {}

    def json(self):
        if self._json is None:
            raise ValueError("not json")
        return self._json


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
        self.urls = []

    def get(self, url, timeout=None):
        self.urls.append(url)
        return self.responses.pop(0)


def client(responses):
    return WindyClient("test-agent", delay_s=0, session=FakeSession(responses), sleep=lambda s: None)


def test_full_size_url():
    assert full_size_url(THUMB) == THUMB.replace("thumbnail", "full")
    with pytest.raises(WindyError):
        full_size_url("https://example.com/other.jpg")


def test_parse_hourly_sorts_and_dedupes():
    payload = [
        {"timestamp": 1794492738000, "url": THUMB},
        {"timestamp": 1794489676000, "url": THUMB},
        {"timestamp": 1794489676000, "url": THUMB},
    ]
    frames = parse_hourly(payload)
    assert [f.ts for f in frames] == [1794489676, 1794492738]
    assert "/full/" in frames[0].url


@pytest.mark.parametrize("payload", [{"error": "x"}, [{"timestamp": "soon"}], [42]])
def test_parse_hourly_rejects_format_change(payload):
    with pytest.raises(WindyError):
        parse_hourly(payload)


def test_retries_on_429_then_succeeds():
    c = client([FakeResponse(429, headers={"Retry-After": "1"}), FakeResponse(200, content=b"img")])
    assert c.image("https://x/img.jpg") == b"img"
    assert c.request_count == 2


def test_no_retry_on_403():
    c = client([FakeResponse(403), FakeResponse(200)])
    with pytest.raises(WindyError, match="HTTP 403"):
        c.image("https://x/img.jpg")
    assert c.request_count == 1


def test_detail_checks_id_and_user_agent():
    c = client([FakeResponse(200, json_data={"id": 5})])
    with pytest.raises(WindyError):
        c.detail(7)
    assert c.session.headers["User-Agent"] == "test-agent"
