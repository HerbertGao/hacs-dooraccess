"""HTTP client to the dooraccess-go daemon (HTTP 8080)."""
from __future__ import annotations

import json
import logging

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)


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

    async def _post_form(self, fields: dict) -> str:
        session = async_get_clientsession(self._hass)
        async with session.post(
            f"{self.base_url}/",
            data=fields,
            timeout=aiohttp.ClientTimeout(total=10),
        ) as resp:
            text = await resp.text()
            if resp.status != 200:
                raise RuntimeError(f"dooraccess HTTP {resp.status}: {text}")
            return text

    async def get_config(self) -> dict:
        session = async_get_clientsession(self._hass)
        async with session.get(
            f"{self.base_url}/config",
            timeout=aiohttp.ClientTimeout(total=5),
        ) as resp:
            if resp.status != 200:
                raise RuntimeError(f"GET /config: HTTP {resp.status}")
            return await resp.json(content_type=None)

    async def handshake(self, api_path: str, access_token: str) -> str:
        """Inject (api, token) into the daemon's state.yaml.

        access_token is the HA Long-Lived Access Token; daemon will send it
        in Authorization: Bearer for every reverse push from now on.
        """
        return await self._post_form({
            "event": "doorlink",
            "data": json.dumps({"api": api_path, "token": access_token}),
        })

    async def unlock(self, sip_from: str, sip_to: str = "") -> str:
        """Trigger unlock.

        - sip_to == "" → daemon ringbuf path (开内门，依赖最近一次响铃记录)
        - sip_to == 外机URI → 直接开外门（家庭网无认证，§13.4）
        """
        return await self._post_form({
            "event": "unlock",
            "from": sip_from,
            "to": sip_to,
        })

    async def appoint(self, sip_from: str, sip_to: str, direct: int) -> str:
        return await self._post_form({
            "event": "appoint",
            "from": sip_from,
            "to": sip_to,
            "direct": str(direct),
        })

    async def bye(self, sip_from: str) -> str:
        return await self._post_form({
            "event": "bye",
            "from": sip_from,
        })

    async def permit(self, sip_from: str, sip_to: str) -> str:
        # daemon returns -8 (project stance: 不实现电梯系统真实集成)
        return await self._post_form({
            "event": "permit",
            "from": sip_from,
            "to": sip_to,
        })
