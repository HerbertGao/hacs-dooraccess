"""HTTP client to the dooraccess-go daemon (HTTP 8080).

v0.2.0 modernize-http-api: 改 REST/JSON 协议表面。
  - 业务: POST /unlock /elev/up /elev/down /bye /permit /ack
  - 控制: PUT /hass (HACS 握手注入 LLT)
  - 元信息: GET /info (HACS 探活 + 兼容性 check)
  - 反向 push body 改 JSON（view.py 同步改 await request.json()）
"""
from __future__ import annotations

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

    # === HTTP method primitives (v0.2.0) ===

    async def _post_json(self, path: str, body: dict | None = None) -> dict:
        """POST JSON body, decode JSON response.

        4xx/5xx → raise RuntimeError with daemon error message;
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
                raise RuntimeError(f"dooraccess POST {path} HTTP {resp.status}: {text}")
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
                raise RuntimeError(f"dooraccess PUT {path} HTTP {resp.status}: {text}")
            return await resp.json(content_type=None)

    async def _get_json(self, path: str) -> dict:
        session = async_get_clientsession(self._hass)
        async with session.get(
            f"{self.base_url}{path}",
            timeout=aiohttp.ClientTimeout(total=5),
        ) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"dooraccess GET {path} HTTP {resp.status}")
            return await resp.json(content_type=None)

    # === Business endpoints ===

    async def get_info(self) -> dict:
        """GET /info — daemon self-description.

        v0.2.0 替代 v0.1 的 GET /config。HACS 探活校验 daemon 字段身份 + 兼容性。
        Returns dict with keys: daemon / version / brand / monitor / outdoor_stations / video.
        """
        return await self._get_json("/info")

    async def handshake(self, api_path: str, access_token: str) -> dict:
        """PUT /hass — inject (api, token) into daemon state.yaml.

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

    async def permit(self, sip_from: str, sip_to: str) -> dict:
        """POST /permit — 电梯放行；daemon 固定返 -8（项目立场不实现）。"""
        return await self._post_json("/permit", {"from": sip_from, "to": sip_to})

    async def ack(self, sip_from: str, sip_to: str) -> dict:
        """POST /ack — 电梯确认；daemon 固定返 -8（项目立场不实现）。"""
        return await self._post_json("/ack", {"from": sip_from, "to": sip_to})
