"""HomeAssistant view receiving doorlink-side push events.

URL: /api/dooraccess/<path_id>
Auth: handled by HA itself — daemon must include `Authorization: Bearer <LLT>`
where LLT is the long-lived access token HACS auto-created at config time
and sent to the daemon via handshake. We don't roll our own auth.
Body (v0.2.0+): JSON `{"event":"<n>", "<k>":"<v>", ...}`
  v0.1.x 是 form-urlencoded；v0.2.0 起 daemon 与 HACS 同步改 JSON。
"""
from __future__ import annotations

import logging

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later

from .const import (
    DOMAIN,
    EVENT_MAP,
    RING_AUTO_CLEAR_SECONDS,
    SIGNAL_STATE_UPDATE,
)

_LOGGER = logging.getLogger(__name__)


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
