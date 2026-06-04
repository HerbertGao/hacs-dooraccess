"""HomeAssistant views for the dooraccess integration.

Two views live here:

1. `DooraccessPushView` — receives daemon→HA reverse push events.
   URL: `/api/dooraccess/<path_id>`
   Auth: handled by HA itself — daemon must include `Authorization: Bearer <LLT>`
   where LLT is the long-lived access token HACS auto-created at config time
   and sent to the daemon via handshake. We don't roll our own auth.
   Body (v0.2.0+): JSON `{"event":"<n>", "<k>":"<v>", ...}`
   v0.1.x 是 form-urlencoded；v0.2.0 起 daemon 与 HACS 同步改 JSON。

2. `DooraccessStreamProxyView` — proxies HA stream/ffmpeg fetches of the
   outdoor camera live stream so the daemon never controls the URL HA's
   stream component opens.
   URL: `/api/dooraccess/<path_id>/stream/<session_id>.<ext>`
   Auth: `requires_auth = False` — capability is the `path_id` segment in the
   URL (16-char `secrets.token_urlsafe`, same secret used for the push view);
   HA stream component pulls without an Authorization header so we can't use
   HA's own auth here.
   v0.3.0 review v4 finding (high, SSRF-via-redirect): when `camera.py` handed
   a daemon-controlled URL (even after same-origin string validation) directly
   to HA's stream/ffmpeg fetcher, a malicious daemon could respond with HTTP
   302/307/308 to e.g. `http://169.254.169.254/` (AWS metadata) or other
   internal HA-network endpoints. ffmpeg follows redirects by default, so
   the same-origin guard on the *initial* URL was bypassed at fetch time.
   This proxy view fetches the daemon stream with `allow_redirects=False`
   and pipes bytes; any 3xx upstream response is rejected with HTTP 502.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import re
from typing import Optional

import aiohttp
from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later

from .const import (
    DOMAIN,
    EVENT_MAP,
    RING_AUTO_CLEAR_SECONDS,
    SIGNAL_AUTOMATION_STATE,
    SIGNAL_STATE_UPDATE,
    SIGNAL_UNLOCK_TRANSIENT,
)

_LOGGER = logging.getLogger(__name__)

# session_id 必须形似 UUID（daemon 生成的是 UUID v4，但本视图不强求 v4 位
# —— 只校验 8-4-4-4-12 hex 形状即可，足以拦截 "../" / 注入字符）。
_SESSION_ID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_ALLOWED_EXTS = ("flv", "mjpeg")
# Content-Type fallback 表（daemon 不返 Content-Type 时按 ext 兜底）
_DEFAULT_CONTENT_TYPES = {
    "flv": "video/x-flv",
    "mjpeg": "multipart/x-mixed-replace; boundary=mjpegstream",
}


class DooraccessPushView(HomeAssistantView):
    requires_auth = True  # HA validates the LLT in Authorization header
    cors_allowed = False

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        path_id: str,
    ) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.url = f"/api/dooraccess/{path_id}"
        self.name = f"api:dooraccess:{path_id}"

    async def post(self, request: web.Request) -> web.Response:
        # v0.2.0: daemon push body is JSON (v0.1.x was form-urlencoded)
        try:
            body = await request.json()
        except Exception as exc:  # noqa: BLE001 — daemon sometimes sends empty body on edge cases
            _LOGGER.warning("dooraccess push: invalid JSON body: %s", exc)
            return web.Response(status=400, text="invalid JSON")
        if not isinstance(body, dict):
            return web.Response(status=400, text="JSON body must be an object")
        event = str(body.get("event", ""))
        fields = {k: v for k, v in body.items() if k != "event"}

        ha_event = EVENT_MAP.get(event)
        if not ha_event:
            _LOGGER.debug("dooraccess push: unknown event %r", event)
            return web.Response(status=200, text="ok")

        data = self.hass.data.get(DOMAIN, {}).get(self.entry_id)
        if data is not None:
            data["online"] = True
            if event == "ring":
                data["ring"] = True
                # v0.1.5: 缓存外机 URI 给"室内机开门"按钮用作 to 参数；
                # 60s 后自动清空（与 ring sensor TTL 对齐），60s 内再次 ring 重置 timer。
                data["last_ring_from"] = fields.get("from", "")
                _schedule_ring_clear(self.hass, self.entry_id)

        # formalize-daemon-auto-unlock: daemon self-unlock 成功后回灌 event=unlock，
        # HACS lock tile 走与手动 unlock 同一 transient 翻转机制（unlocked 1-2s →
        # locked）。invariant：收 event=unlock **只**翻 tile，**禁**再调任何 unlock
        # API（self-unlock 已在 daemon 完成；HACS 无自发 unlock 路径）。
        if event == "unlock":
            async_dispatcher_send(
                self.hass, f"{SIGNAL_UNLOCK_TRANSIENT}_{self.entry_id}"
            )

        # formalize-daemon-auto-unlock: daemon 静默重启后 push 当前 flag，HACS
        # switch 据此收敛到 daemon SoT。**类型契约**：push 字段是 string
        # "true"/"false"（map[string]string 编码），必须 `== "true"` 显式转 bool，
        # 禁 `bool(fields["auto_unlock"])`（`bool("false") == True` 陷阱）。
        if event == "automation_state":
            async_dispatcher_send(
                self.hass,
                f"{SIGNAL_AUTOMATION_STATE}_{self.entry_id}",
                {
                    "auto_unlock": str(fields.get("auto_unlock", "")).lower() == "true",
                    "auto_hangup": str(fields.get("auto_hangup", "")).lower() == "true",
                },
            )

        async_dispatcher_send(self.hass, f"{SIGNAL_STATE_UPDATE}_{self.entry_id}")
        self.hass.bus.async_fire(
            ha_event, {"entry_id": self.entry_id, **dict(fields)}
        )

        _LOGGER.info("dooraccess push: %s %s", event, dict(fields))
        return web.Response(status=200, text="ok")


def _schedule_ring_clear(hass: HomeAssistant, entry_id: str) -> None:
    """Schedule clearing ring + last_ring_from after RING_AUTO_CLEAR_SECONDS.

    重复响铃在 window 内：取消上次 timer，重新 schedule（不累加，与 daemon 旧 ring buffer 行为一致）。
    """
    data = hass.data.get(DOMAIN, {}).get(entry_id)
    if data is None:
        return

    # 取消上一次 schedule 的 timer（如果还没 fire）
    prev_unsub = data.pop("_ring_clear_unsub", None)
    if prev_unsub is not None:
        prev_unsub()

    @callback
    def _clear(_now) -> None:
        d = hass.data.get(DOMAIN, {}).get(entry_id)
        if d is None:
            return
        d["ring"] = False
        d["last_ring_from"] = ""
        d.pop("_ring_clear_unsub", None)
        async_dispatcher_send(hass, f"{SIGNAL_STATE_UPDATE}_{entry_id}")

    data["_ring_clear_unsub"] = async_call_later(hass, RING_AUTO_CLEAR_SECONDS, _clear)


class DooraccessStreamProxyView(HomeAssistantView):
    """Proxy daemon→HA video stream fetches to defeat redirect-based SSRF.

    Registered once globally (URL contains `path_id` capability so a single
    view dispatches to the right entry by lookup in `hass.data[DOMAIN]`).
    HA stream / ffmpeg pulls without an Authorization header, so we can't use
    `requires_auth=True`; instead the URL contains the per-entry `path_id`
    secret (same one already used for the push view) which we constant-time
    compare against entries.
    """

    requires_auth = False
    cors_allowed = False
    url = "/api/dooraccess/{path_id}/stream/{session_id}.{ext}"
    name = "api:dooraccess:stream"

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    def _find_entry_by_path_id(self, path_id: str) -> Optional[str]:
        """Return entry_id whose `path_id` matches, else None.

        Constant-time compare to avoid timing-based path_id enumeration even
        though path_id is 16 chars of token_urlsafe (~96 bits) — defense in depth.
        """
        domain_data = self.hass.data.get(DOMAIN, {})
        for entry_id, data in domain_data.items():
            stored = data.get("path_id")
            if not isinstance(stored, str):
                continue
            if hmac.compare_digest(stored, path_id):
                return entry_id
        return None

    async def get(
        self, request: web.Request, path_id: str, session_id: str, ext: str
    ) -> web.StreamResponse:
        # 1) path_id capability check
        entry_id = self._find_entry_by_path_id(path_id)
        if entry_id is None:
            return web.Response(status=404, text="unknown path_id")

        # 2) shape checks on session_id + ext (defense in depth: daemon URL is
        # built server-side from session_id, so anything weird here means
        # tampering, not normal HA stream behavior)
        if ext not in _ALLOWED_EXTS:
            return web.Response(status=404, text="unsupported ext")
        if not _SESSION_ID_RE.match(session_id):
            return web.Response(status=400, text="bad session_id")

        data = self.hass.data.get(DOMAIN, {}).get(entry_id) or {}
        host = data.get("host")
        port = data.get("port")
        if not host or not port:
            return web.Response(status=503, text="daemon not configured")

        daemon_url = f"http://{host}:{port}/video/{session_id}/stream.{ext}"

        session = async_get_clientsession(self.hass)
        # No total timeout — live stream; sock_read guards against silent
        # daemon hangs (server stops sending bytes).
        timeout = aiohttp.ClientTimeout(total=None, sock_read=30, sock_connect=10)

        try:
            daemon_resp_ctx = session.get(
                daemon_url,
                allow_redirects=False,  # ★ the actual SSRF-via-redirect fix
                timeout=timeout,
            )
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("dooraccess stream proxy: connect setup failed: %s", exc)
            return web.Response(status=502, text="upstream connect failed")

        try:
            async with daemon_resp_ctx as daemon_resp:
                # 3) reject any redirect response — this is the whole point of
                # the proxy: daemon must not be allowed to redirect HA's
                # ffmpeg fetcher to arbitrary internal/external URLs.
                if 300 <= daemon_resp.status < 400:
                    _LOGGER.warning(
                        "dooraccess stream proxy: daemon returned %d redirect "
                        "to %r — rejecting (SSRF guard)",
                        daemon_resp.status,
                        daemon_resp.headers.get("Location", ""),
                    )
                    return web.Response(status=502, text="upstream redirect rejected")
                if daemon_resp.status >= 400:
                    body = await daemon_resp.text()
                    _LOGGER.info(
                        "dooraccess stream proxy: daemon HTTP %d: %s",
                        daemon_resp.status,
                        body[:200],
                    )
                    return web.Response(status=daemon_resp.status, text=body)

                # 4) 2xx — pipe bytes
                content_type = daemon_resp.headers.get(
                    "Content-Type", _DEFAULT_CONTENT_TYPES.get(ext, "application/octet-stream")
                )
                proxied = web.StreamResponse(
                    status=200,
                    headers={"Content-Type": content_type},
                )
                await proxied.prepare(request)
                try:
                    async for chunk in daemon_resp.content.iter_any():
                        if not chunk:
                            break
                        await proxied.write(chunk)
                except (asyncio.CancelledError, ConnectionResetError):
                    # HA stream / ffmpeg disconnected — normal, don't crash
                    raise
                except Exception as exc:  # noqa: BLE001
                    _LOGGER.debug("dooraccess stream proxy: pipe ended: %s", exc)
                return proxied
        except asyncio.CancelledError:
            raise
        except aiohttp.ClientError as exc:
            _LOGGER.warning("dooraccess stream proxy: upstream error: %s", exc)
            return web.Response(status=502, text="upstream error")
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("dooraccess stream proxy: unexpected error: %s", exc)
            return web.Response(status=502, text="upstream error")
