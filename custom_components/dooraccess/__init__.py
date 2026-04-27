"""DoorAccess integration: HA front-end for the dooraccess-go daemon."""
from __future__ import annotations

import asyncio
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .api import DooraccessAPI
from .const import (
    API_URL_TEMPLATE,
    CONF_ACCESS_TOKEN,
    CONF_HOST,
    CONF_PATH_ID,
    CONF_PORT,
    CONF_REFRESH_TOKEN_ID,
    DOMAIN,
    PLATFORMS,
    SIGNAL_STATE_UPDATE,
)
from .view import DooraccessPushView

_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    hass.data.setdefault(DOMAIN, {})
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    host: str = entry.data[CONF_HOST]
    port: int = entry.data[CONF_PORT]
    path_id: str = entry.data[CONF_PATH_ID]
    access_token: str = entry.data[CONF_ACCESS_TOKEN]

    api = DooraccessAPI(hass, host, port)

    view = DooraccessPushView(hass, entry.entry_id, path_id)
    hass.http.register_view(view)

    hass.data[DOMAIN][entry.entry_id] = {
        "api": api,
        "view": view,
        "host": host,
        "port": port,
        "path_id": path_id,
        "ring": False,
        "online": False,
        # v0.1.5 decouple-automation: 缓存最近一次响铃的外机 URI（60s TTL）。
        # 室内机开门按钮 available property 看这个；空 = 按钮 unavailable。
        "last_ring_from": "",
        # auto_hangup switch 状态镜像（switch entity 切换时同步），button.async_press 读它
        # 决定 unlock 成功后是否 schedule bye。
        "auto_hangup_on": False,
    }

    api_path = API_URL_TEMPLATE.format(path_id=path_id)
    asyncio.create_task(_handshake(hass, entry.entry_id, api, api_path, access_token))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _handshake(
    hass: HomeAssistant,
    entry_id: str,
    api: DooraccessAPI,
    api_path: str,
    access_token: str,
) -> None:
    """POST event=doorlink to inject (api, token) into the daemon's state.yaml.

    From now on the daemon pushes to http://<ha>:<port><api_path> using
    `Authorization: Bearer <access_token>`, which HA validates against its
    auth registry.
    """
    try:
        result = await api.handshake(api_path, access_token)
        _LOGGER.info("dooraccess handshake OK: %s", result)
        data = hass.data.get(DOMAIN, {}).get(entry_id)
        if data is not None:
            data["online"] = True
            async_dispatcher_send(hass, f"{SIGNAL_STATE_UPDATE}_{entry_id}")
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("dooraccess handshake failed: %s", exc)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Revoke the LLT created at config time when the integration is removed."""
    if rid := entry.data.get(CONF_REFRESH_TOKEN_ID):
        token = hass.auth.async_get_refresh_token(rid)
        if token is not None:
            hass.auth.async_remove_refresh_token(token)
            _LOGGER.info("dooraccess: revoked refresh token %s", rid)
