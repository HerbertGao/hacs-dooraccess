"""DoorAccess buttons: 4 non-unlock actions mapped to daemon events.

v0.3.1 unlock-as-lock-entity: `button.unlock` + `button.unlock_outdoor` 删除，
功能合并到 `lock.dooraccess_unlock`（lock.py，HomeKit Lock Mechanism）。
仅保留非 unlock 语义的 button：
  - `bye` 挂断
  - `elev_permit` 电梯放行
  - `elev_up` / `elev_down` 呼梯

`_check_unlock_response` helper 留在本文件（lock.py 也 import 用）。

formalize-daemon-auto-unlock (v0.10.0)：`_maybe_schedule_auto_hangup` 已删除——
auto-hangup 改由 daemon 驱动（self-unlock 成功后 daemon 自发外机目标 req=708），
HACS 不再在 unlock 成功后 schedule bye。
"""
from __future__ import annotations

import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import DooraccessAPI
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

_ICONS = {
    "bye": "mdi:phone-hangup",
    "elev_permit": "mdi:elevator",
    "elev_up": "mdi:elevator-up",
    "elev_down": "mdi:elevator-down",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    api: DooraccessAPI = data["api"]

    try:
        # v0.2.0+: GET /info 替代 GET /config（modernize-http-api）
        info = await api.get_info()
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("dooraccess: get_info failed (using empty defaults): %s", exc)
        info = {}

    monitor = info.get("monitor", "")
    outdoor_stations = info.get("outdoor_stations") or []
    outdoor = outdoor_stations[0]["sip"] if outdoor_stations else ""

    entities: list[ButtonEntity] = []
    for kind in ("bye", "elev_permit", "elev_up", "elev_down"):
        entities.append(DooraccessButton(entry.entry_id, api, kind, monitor, outdoor))

    async_add_entities(entities)


class DooraccessButton(ButtonEntity):
    """Plain button: outdoor unlock / bye / elev × 3."""

    _attr_has_entity_name = True

    def __init__(
        self,
        entry_id: str,
        api: DooraccessAPI,
        kind: str,
        monitor: str,
        outdoor: str,
    ) -> None:
        self._entry_id = entry_id
        self._api = api
        self._kind = kind
        self._monitor = monitor
        self._outdoor = outdoor
        self._attr_unique_id = f"{entry_id}_{kind}"
        self._attr_translation_key = kind
        self._attr_icon = _ICONS.get(kind)

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry_id)},
            name="DoorAccess",
            manufacturer="anjubao",
            model="dooraccess-go replica",
        )

    async def async_press(self) -> None:
        kind = self._kind
        try:
            if kind == "bye":
                resp = await self._api.bye(self._monitor)
                _LOGGER.info("dooraccess press %s -> %s", kind, resp)
            elif kind == "elev_permit":
                resp = await self._api.permit(self._monitor, self._outdoor)
                _LOGGER.info("dooraccess press %s -> %s", kind, resp)
            elif kind == "elev_up":
                resp = await self._api.appoint(self._monitor, self._outdoor, 1)
                _LOGGER.info("dooraccess press %s -> %s", kind, resp)
            elif kind == "elev_down":
                resp = await self._api.appoint(self._monitor, self._outdoor, 2)
                _LOGGER.info("dooraccess press %s -> %s", kind, resp)
            else:
                _LOGGER.warning("unknown button kind: %s", kind)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.error("dooraccess press %s failed: %s", kind, exc)
            raise


def _check_unlock_response(resp: object) -> tuple[bool, str | None]:
    """Return (True, None) if daemon confirms unlock succeeded; (False, diagnostic) otherwise.

    v0.3.1 review v3+v4: daemon returns HTTP 200 + JSON `{"result": int}`; non-zero
    result is business-level failure (silent FIN / state machine refused / protocol
    error / wire timeout / unsupported / outdoor offline 等). Callers should treat
    as failure: the service-call path (lock.async_unlock) raises HomeAssistantError so
    HA caller / HomeKit Lock tile see failure. (formalize-daemon-auto-unlock: the
    former fire-and-forget switch._on_ring path was removed — self-unlock now runs in
    the daemon; this helper is used only by lock.async_unlock.)
    """
    if not isinstance(resp, dict):
        return False, f"non-dict response: {resp!r}"
    result = resp.get("result")
    if result != 0:
        return False, f"result={result}, body={resp}"
    return True, None
