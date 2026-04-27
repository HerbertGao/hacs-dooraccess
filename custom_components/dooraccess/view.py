"""HomeAssistant view receiving doorlink-side push events.

URL: /api/dooraccess/<path_id>
Auth: handled by HA itself — daemon must include `Authorization: Bearer <LLT>`
where LLT is the long-lived access token HACS auto-created at config time
and sent to the daemon via handshake. We don't roll our own auth.
Body: form-urlencoded "event=<n>&<k>=<v>&..."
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
        post = await request.post()
        event = post.get("event", "")
        fields = {k: v for k, v in post.items() if k != "event"}

        ha_event = EVENT_MAP.get(event)
        if not ha_event:
            _LOGGER.debug("dooraccess push: unknown event %r", event)
            return web.Response(status=200, text="ok")

        data = self.hass.data.get(DOMAIN, {}).get(self.entry_id)
        if data is not None:
            data["online"] = True
            if event == "ring":
                data["ring"] = True
                _schedule_ring_clear(self.hass, self.entry_id)

        async_dispatcher_send(self.hass, f"{SIGNAL_STATE_UPDATE}_{self.entry_id}")
        self.hass.bus.async_fire(
            ha_event, {"entry_id": self.entry_id, **dict(fields)}
        )

        _LOGGER.info("dooraccess push: %s %s", event, dict(fields))
        return web.Response(status=200, text="ok")


def _schedule_ring_clear(hass: HomeAssistant, entry_id: str) -> None:
    @callback
    def _clear(_now) -> None:
        d = hass.data.get(DOMAIN, {}).get(entry_id)
        if d is not None and d.get("ring"):
            d["ring"] = False
            async_dispatcher_send(hass, f"{SIGNAL_STATE_UPDATE}_{entry_id}")

    async_call_later(hass, RING_AUTO_CLEAR_SECONDS, _clear)
