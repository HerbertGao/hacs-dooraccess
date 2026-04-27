"""Config flow for dooraccess.

UX: user types Host (and optionally Port/Name) only. The integration creates
its own Long-Lived Access Token via HA's auth API, scoped to the integration
owner; the LLT is later sent to the daemon via handshake so the daemon can
push events back authenticated as that LLT. No tokens are typed by the user.
"""
from __future__ import annotations

import logging
import secrets
from datetime import timedelta
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.auth.models import TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_ACCESS_TOKEN,
    CONF_HOST,
    CONF_NAME,
    CONF_PATH_ID,
    CONF_PORT,
    CONF_REFRESH_TOKEN_ID,
    DEFAULT_NAME,
    DEFAULT_PORT,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

LLT_LIFETIME = timedelta(days=3650)


class DooraccessConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST]
            port = user_input.get(CONF_PORT, DEFAULT_PORT)
            name = user_input.get(CONF_NAME, DEFAULT_NAME)

            try:
                session = async_get_clientsession(self.hass)
                async with session.get(
                    f"http://{host}:{port}/config",
                    timeout=aiohttp.ClientTimeout(total=5),
                ) as resp:
                    if resp.status != 200:
                        errors["base"] = "cannot_connect"
                    else:
                        cfg = await resp.json(content_type=None)
                        # v0.1.6+: 校验 daemon 身份字段（防误连恶意本地 HTTP 服务窃取
                        # 后续握手发出的 HA-LLT）。daemon 是 dooraccess-go 自报的固定常量，
                        # 不是来自用户配置的 brand。
                        if cfg.get("daemon") != "dooraccess-go":
                            errors["base"] = "wrong_daemon"
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning("config_flow probe failed: %s", exc)
                errors["base"] = "cannot_connect"

            if not errors:
                await self.async_set_unique_id(f"{host}:{port}")
                self._abort_if_unique_id_configured()

                # Auto-create a Long-Lived Access Token tied to the HA owner.
                # Daemon will use this in Authorization: Bearer when pushing back.
                user = await _pick_user(self.hass)
                if user is None:
                    errors["base"] = "no_user"
                else:
                    refresh_token = await self.hass.auth.async_create_refresh_token(
                        user,
                        client_name=f"DoorAccess ({name})",
                        token_type=TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN,
                        access_token_expiration=LLT_LIFETIME,
                    )
                    access_token = self.hass.auth.async_create_access_token(refresh_token)

                    return self.async_create_entry(
                        title=name,
                        data={
                            CONF_HOST: host,
                            CONF_PORT: port,
                            CONF_NAME: name,
                            CONF_PATH_ID: secrets.token_urlsafe(16),
                            CONF_REFRESH_TOKEN_ID: refresh_token.id,
                            CONF_ACCESS_TOKEN: access_token,
                        },
                    )

        schema = vol.Schema({
            vol.Required(CONF_HOST): str,
            vol.Optional(CONF_PORT, default=DEFAULT_PORT): int,
            vol.Optional(CONF_NAME, default=DEFAULT_NAME): str,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)


async def _pick_user(hass):
    """Pick the owner user (or first active human user) for LLT ownership."""
    users = await hass.auth.async_get_users()
    for u in users:
        if u.is_owner and u.is_active and not u.system_generated:
            return u
    for u in users:
        if u.is_active and not u.system_generated:
            return u
    return None
