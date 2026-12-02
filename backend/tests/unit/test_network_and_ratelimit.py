import json

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import ServiceUnavailableError, ValidationFailedError
from app.core.ratelimit import RateLimiter
from app.services.network import ToxiproxyClient, kbps_to_toxiproxy_rate


class FakeToxiproxy:
    def __init__(self):
        self.toxics: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path))
        path = request.url.path
        if request.method == "GET" and path == "/proxies/media/toxics":
            return httpx.Response(200, json=list(self.toxics.values()))
        if request.method == "POST" and path == "/proxies/media/toxics":
            body = json.loads(request.content)
            self.toxics[body["name"]] = body
            return httpx.Response(200, json=body)
        if request.method == "DELETE":
            name = path.rsplit("/", 1)[-1]
            return httpx.Response(204 if self.toxics.pop(name, None) else 404)
        return httpx.Response(404)


@pytest.fixture
def toxi():
    fake = FakeToxiproxy()
    settings = Settings(_env_file=None, toxiproxy_url="http://toxi:8474")
    return fake, ToxiproxyClient(settings, transport=httpx.MockTransport(fake.handler))


def test_rate_conversion():
    assert kbps_to_toxiproxy_rate(10_000) == 1250
    assert kbps_to_toxiproxy_rate(1_500) == 188
    assert kbps_to_toxiproxy_rate(500) == 62
    assert kbps_to_toxiproxy_rate(1) == 1


async def test_apply_and_read_back_presets(toxi):
    fake, client = toxi
    assert await client.active_preset() == "unthrottled"

    await client.apply("3g")
    assert fake.toxics["sf_bandwidth"]["attributes"] == {"rate": 188}
    assert fake.toxics["sf_bandwidth"]["stream"] == "downstream"
    assert fake.toxics["sf_latency"]["attributes"]["latency"] == 100
    assert await client.active_preset() == "3g"

    await client.apply("unthrottled")
    assert fake.toxics == {}
    assert await client.active_preset() == "unthrottled"


async def test_unknown_preset(toxi):
    _, client = toxi
    with pytest.raises(ValidationFailedError):
        await client.apply("5g")


async def test_unreachable_toxiproxy():
    def boom(_request):
        raise httpx.ConnectError("refused")

    client = ToxiproxyClient(Settings(_env_file=None), transport=httpx.MockTransport(boom))
    with pytest.raises(ServiceUnavailableError):
        await client.active_preset()
    with pytest.raises(ServiceUnavailableError):
        await client.apply("4g")


async def test_memory_rate_limiter():
    limiter = RateLimiter(redis=None)
    results = [(await limiter.hit("k", limit=3))[0] for _ in range(5)]
    assert results == [True, True, True, False, False]
    assert (await limiter.hit("other", limit=3))[0] is True
