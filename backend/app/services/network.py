"""Toxiproxy control for the network-simulation demo panel.

Toxiproxy's ``bandwidth`` toxic limits each *connection* (rate in KB/s). Players open several
connections (video + audio segments), so this is an approximation of a real link. Good enough to
watch ABR react; the Playwright tests use Chrome's network emulation for precise numbers.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.core.config import Settings
from app.core.errors import ServiceUnavailableError, ValidationFailedError


@dataclass(frozen=True, slots=True)
class Preset:
    id: str
    label: str
    kbps: int | None  # None = unthrottled
    latency_ms: int


PRESETS: tuple[Preset, ...] = (
    Preset("unthrottled", "Unthrottled", None, 0),
    Preset("4g", "4G (~10 Mbps)", 10_000, 40),
    Preset("3g", "3G (~1.5 Mbps)", 1_500, 100),
    Preset("slow", "Slow (~500 kbps)", 500, 200),
)
PRESETS_BY_ID = {p.id: p for p in PRESETS}

_BW_TOXIC = "sf_bandwidth"
_LAT_TOXIC = "sf_latency"


def kbps_to_toxiproxy_rate(kbps: int) -> int:
    """Toxiproxy's bandwidth toxic takes KB/s (kilobytes)."""
    return max(1, round(kbps / 8))


class ToxiproxyClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self.proxy = settings.toxiproxy_proxy_name
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        # Removing a bandwidth toxic blocks until in-flight throttled transfers drain, which can
        # take a while at low rates, so allow a generous read timeout.
        return httpx.AsyncClient(
            base_url=self.settings.toxiproxy_url,
            timeout=httpx.Timeout(30.0, connect=3.0),
            transport=self._transport,
        )

    async def active_preset(self) -> str:
        async with self._client() as client:
            try:
                resp = await client.get(f"/proxies/{self.proxy}/toxics")
            except httpx.HTTPError as exc:
                raise ServiceUnavailableError(f"Toxiproxy unreachable: {exc}") from exc
            if resp.status_code != 200:
                raise ServiceUnavailableError(f"Toxiproxy proxy '{self.proxy}' not found")
            for toxic in resp.json():
                if toxic.get("name") == _BW_TOXIC:
                    rate_kb = int(toxic["attributes"]["rate"])
                    for p in PRESETS:
                        if p.kbps and kbps_to_toxiproxy_rate(p.kbps) == rate_kb:
                            return p.id
                    return "custom"
            return "unthrottled"

    async def apply(self, preset_id: str) -> Preset:
        preset = PRESETS_BY_ID.get(preset_id)
        if preset is None:
            raise ValidationFailedError(
                f"Unknown preset '{preset_id}'", details={"allowed": list(PRESETS_BY_ID)}
            )
        async with self._client() as client:
            try:
                for name in (_BW_TOXIC, _LAT_TOXIC):
                    await client.delete(f"/proxies/{self.proxy}/toxics/{name}")
                if preset.kbps is not None:
                    await self._add(
                        client,
                        _BW_TOXIC,
                        "bandwidth",
                        {"rate": kbps_to_toxiproxy_rate(preset.kbps)},
                    )
                if preset.latency_ms:
                    await self._add(
                        client, _LAT_TOXIC, "latency", {"latency": preset.latency_ms, "jitter": 0}
                    )
            except httpx.HTTPError as exc:
                raise ServiceUnavailableError(f"Toxiproxy unreachable: {exc}") from exc
        return preset

    async def _add(
        self, client: httpx.AsyncClient, name: str, kind: str, attributes: dict[str, int]
    ) -> None:
        resp = await client.post(
            f"/proxies/{self.proxy}/toxics",
            json={"name": name, "type": kind, "stream": "downstream", "attributes": attributes},
        )
        if resp.status_code >= 300:
            raise ServiceUnavailableError(f"Toxiproxy rejected toxic: {resp.text}")
