"""HTTP client to the dooraccess-rs companion daemon (default HTTP 8080).

v0.2.0 modernize-http-api: 改 REST/JSON 协议表面。
  - 业务: POST /unlock /elev/up /elev/down /bye /permit /ack
  - 控制: PUT /hass (HACS 握手注入 LLT)
  - 元信息: GET /info (HACS 探活 + 兼容性 check)
  - 反向 push body 改 JSON（view.py 同步改 await request.json()）
"""
from __future__ import annotations

import logging
from urllib.parse import urlparse

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)


class DooraccessHTTPError(RuntimeError):
    """Raised when daemon returns 4xx/5xx.

    v0.3.0 Codex review v2 finding #1：保留 status code 让 caller（__init__.py
    setup）区分可重试 (5xx/408) vs. 非可重试 (4xx) HTTP 错误，避免之前所有
    HTTP 错误都被 generic `except Exception` 吞成 "info={}"，导致 camera
    platform 永久空 entity。
    """

    def __init__(self, method: str, path: str, status: int, body: str = "") -> None:
        self.status = status
        self.method = method
        self.path = path
        self.body = body
        super().__init__(f"dooraccess {method} {path} HTTP {status}: {body}")


class DooraccessAPI:
    """Async client for HA → daemon traffic.

    No client-side auth — daemon's HTTP 8080 is unauthenticated by design
    (project stance §13.4: same as upstream xswxm/doorlink). Reverse push
    from daemon → HA *is* Bearer-authenticated (handled in view.py).
    """

    def __init__(self, hass: HomeAssistant, host: str, port: int) -> None:
        self._hass = hass
        self._host = host
        self._port = port

    @property
    def base_url(self) -> str:
        return f"http://{self._host}:{self._port}"

    # === HTTP method primitives (v0.2.0) ===

    async def _post_json(self, path: str, body: dict | None = None) -> dict:
        """POST JSON body, decode JSON response.

        4xx/5xx → raise DooraccessHTTPError with status preserved;
        200 + JSON → return decoded dict (typically {"result": int}).
        """
        session = async_get_clientsession(self._hass)
        async with session.post(
            f"{self.base_url}{path}",
            json=body or {},
            timeout=aiohttp.ClientTimeout(total=10),
        ) as resp:
            if resp.status >= 400:
                text = await resp.text()
                raise DooraccessHTTPError("POST", path, resp.status, text)
            return await resp.json(content_type=None)

    async def _put_json(self, path: str, body: dict) -> dict:
        session = async_get_clientsession(self._hass)
        async with session.put(
            f"{self.base_url}{path}",
            json=body,
            timeout=aiohttp.ClientTimeout(total=5),
        ) as resp:
            if resp.status >= 400:
                text = await resp.text()
                raise DooraccessHTTPError("PUT", path, resp.status, text)
            return await resp.json(content_type=None)

    async def _get_json(self, path: str) -> dict:
        session = async_get_clientsession(self._hass)
        async with session.get(
            f"{self.base_url}{path}",
            timeout=aiohttp.ClientTimeout(total=5),
        ) as resp:
            if resp.status >= 400:
                raise DooraccessHTTPError("GET", path, resp.status)
            return await resp.json(content_type=None)

    # === URL helpers ===

    def resolve_stream_url(self, rel_or_abs: str) -> str | None:
        """DEPRECATED (v0.3.0 review v4): no longer used by camera.py.

        v0.3.0 review v4 (high, SSRF-via-redirect) replaced the same-origin
        URL validation with a HA-side proxy view (`DooraccessStreamProxyView`
        in view.py) that fetches the daemon stream with `allow_redirects=False`
        and pipes bytes. A daemon-controlled URL is no longer handed to HA's
        stream/ffmpeg fetcher at all, so even string-level same-origin checks
        on daemon URLs are obsolete (HA never opens the daemon URL directly,
        and ffmpeg can't be redirected to internal hosts via 3xx upstream
        responses).

        Kept here for backward compatibility in case downstream code calls
        it; semantics unchanged.

        - Empty input → return as-is (caller already special-cases).
        - Same-origin absolute URL → return unchanged.
        - Cross-origin absolute URL → return None (caller logs + falls back).
        - Daemon-relative (`/video/...`) or bare relative (`video/...`) →
          prefix with `base_url`.
        """
        if not rel_or_abs:
            return rel_or_abs
        if rel_or_abs.startswith(("http://", "https://")):
            try:
                parsed = urlparse(rel_or_abs)
            except ValueError:
                return None
            scheme = (parsed.scheme or "").lower()
            host = (parsed.hostname or "").lower()
            # Daemon is plain HTTP only — reject https as cross-origin.
            if scheme != "http":
                return None
            # Effective port: explicit, else scheme default.
            try:
                port = parsed.port if parsed.port is not None else 80
            except ValueError:
                return None
            expected_host = self._host.lower()
            if host == expected_host and port == self._port:
                return rel_or_abs
            return None
        if rel_or_abs.startswith("/"):
            return f"{self.base_url}{rel_or_abs}"
        return f"{self.base_url}/{rel_or_abs}"

    # === Business endpoints ===

    async def get_info(self) -> dict:
        """GET /info — daemon self-description.

        v0.2.0 替代 v0.1 的 GET /config。HACS 探活校验 daemon 字段身份 + 兼容性。
        Returns dict with keys: daemon / version / brand / monitor / outdoor_stations / video.
        """
        return await self._get_json("/info")

    async def handshake(self, api_path: str, access_token: str) -> dict:
        """PUT /hass — inject (api, token) for HA reverse push (see dooraccess-rs docs if unimplemented).

        access_token is the HA Long-Lived Access Token; daemon will send it
        in Authorization: Bearer for every reverse push from now on.

        Returns {"result": int, "api": str} — api echo for verification.
        """
        return await self._put_json("/hass", {"api": api_path, "token": access_token})

    async def unlock(self, sip_from: str, sip_to: str) -> dict:
        """POST /unlock — open door at outdoor station `sip_to`.

        v0.2.0+: `sip_to` 必填（v0.1.5 起 daemon 不再支持 to=空 ringbuf 路径，
        HACS 端缓存最近 ring 的外机 URI 作 sip_to）。
        """
        return await self._post_json("/unlock", {"from": sip_from, "to": sip_to})

    async def appoint(self, sip_from: str, sip_to: str, direct: int) -> dict:
        """POST /elev/up | /elev/down — 呼梯（direct: 1=上行, 2=下行）。

        v0.2.0: 拆成两个 endpoint（与 button.py 两个 button 一一对应）。
        """
        path = "/elev/up" if direct == 1 else "/elev/down"
        return await self._post_json(path, {"from": sip_from, "to": sip_to})

    async def bye(self, sip_from: str) -> dict:
        return await self._post_json("/bye", {"from": sip_from})

    # === Automation flag control plane (formalize-daemon-auto-unlock) ===

    async def auto_unlock(self, on: bool) -> dict:
        """POST /auto_unlock — toggle daemon ring-triggered self-unlock flag.

        daemon is the single source of truth: persists flags (dooraccess-rs automation state file)
        and executes self-unlock itself.
        Returns {"result": 0, "auto_unlock": <bool>}.
        """
        return await self._post_json("/auto_unlock", {"on": on})

    async def auto_hangup(self, on: bool) -> dict:
        """POST /auto_hangup — toggle daemon auto-hangup flag.

        Returns {"result": 0, "auto_hangup": <bool>}.
        """
        return await self._post_json("/auto_hangup", {"on": on})

    async def get_automation(self) -> dict:
        """GET /automation — read both daemon automation flags in one call.

        Uses a dedicated path (NOT GET /auto_unlock, which would collide with
        the POST /auto_unlock path → httpx mux panic; NOT GET /info, whose body
        is rendered from cfg-only and can't see runtime state). Returns real
        JSON bools: {"result": 0, "auto_unlock": <bool>, "auto_hangup": <bool>}.
        """
        return await self._get_json("/automation")

    async def permit(self, sip_from: str, sip_to: str) -> dict:
        """POST /permit — 电梯放行；daemon 固定返 -8（项目立场不实现）。"""
        return await self._post_json("/permit", {"from": sip_from, "to": sip_to})

    async def ack(self, sip_from: str, sip_to: str) -> dict:
        """POST /ack — 电梯确认；daemon 固定返 -8（项目立场不实现）。"""
        return await self._post_json("/ack", {"from": sip_from, "to": sip_to})

    # === Video forward endpoints (v0.3.0 add-video-forward) ===

    async def video_start(self, outdoor: str) -> dict:
        """POST /video/start — start preview session for outdoor.

        Returns {"session_id": str, "stream_url": str, "ttl": int}.
        Raises RuntimeError on 4xx/5xx including:
          - 503 video forward disabled / outdoor offline
          - 409 conflict with another active outdoor session
        """
        return await self._post_json("/video/start", {"outdoor": outdoor})

    async def video_stop(self, outdoor: str) -> dict:
        """POST /video/stop — terminate preview session (idempotent)."""
        return await self._post_json("/video/stop", {"outdoor": outdoor})

    def video_snapshot_url(self, session_id: str) -> str:
        """Build the snapshot URL.

        v0.3.0: daemon returns 503 here (hAP 无 H.264 → JPEG 解码能力)；
        HA Camera 默认会从 stream_source 用 ffmpeg 抓帧 fallback。本 method 仅
        留给愿意直接 curl 的调试用户。
        """
        return f"{self.base_url}/video/{session_id}/snapshot.jpg"
