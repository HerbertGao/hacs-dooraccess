"""DoorAccess buttons: 5 actions mapped to daemon events."""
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
    "unlock": "mdi:lock-open",
    "unlock_outdoor": "mdi:door-open",
    "bye": "mdi:phone-hangup",
    "elev_permit": "mdi:elevator",
    "elev_up": "mdi:elevator-up",
    "elev_down": "mdi:elevator-down",
}

_BUTTONS = list(_ICONS.keys())


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    api: DooraccessAPI = data["api"]

    try:
        cfg = await api.get_config()
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("dooraccess: get_config failed (using empty defaults): %s", exc)
        cfg = {}

    monitor = cfg.get("sip", "")
    stations = cfg.get("stations") or []
    outdoor = stations[0]["sip"] if stations else ""

    async_add_entities(
        DooraccessButton(entry.entry_id, api, kind, monitor, outdoor)
        for kind in _BUTTONS
    )


class DooraccessButton(ButtonEntity):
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
            if kind == "unlock":
                resp = await self._api.unlock(self._monitor, "")
            elif kind == "unlock_outdoor":
                resp = await self._api.unlock(self._monitor, self._outdoor)
            elif kind == "bye":
                resp = await self._api.bye(self._monitor)
            elif kind == "elev_permit":
                resp = await self._api.permit(self._monitor, self._outdoor)
            elif kind == "elev_up":
                resp = await self._api.appoint(self._monitor, self._outdoor, 1)
            elif kind == "elev_down":
                resp = await self._api.appoint(self._monitor, self._outdoor, 2)
            else:
                _LOGGER.warning("unknown button kind: %s", kind)
                return
            _LOGGER.info("dooraccess press %s -> %s", kind, resp)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.error("dooraccess press %s failed: %s", kind, exc)
            raise
