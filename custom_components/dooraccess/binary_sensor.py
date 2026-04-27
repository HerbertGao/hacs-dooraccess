"""DoorAccess binary sensors: ring + online."""
from __future__ import annotations

import logging

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_STATE_UPDATE

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([
        DooraccessRingSensor(entry.entry_id),
        DooraccessOnlineSensor(entry.entry_id),
    ])


class _BaseSensor(BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry_id: str, kind: str) -> None:
        self._entry_id = entry_id
        self._kind = kind
        self._attr_unique_id = f"{entry_id}_{kind}"
        self._attr_translation_key = kind

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_STATE_UPDATE}_{self._entry_id}",
                self._handle_update,
            )
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry_id)},
            name="DoorAccess",
            manufacturer="anjubao",
            model="dooraccess-go replica",
        )

    def _entry_data(self) -> dict:
        return self.hass.data.get(DOMAIN, {}).get(self._entry_id, {})


class DooraccessRingSensor(_BaseSensor):
    # v0.3.0 add-video-forward §16.2：OCCUPANCY → DOORBELL，让 HA homekit
    # integration 自动识别为 HomeKit Doorbell（与 camera entity DOORBELL 配合）。
    # 旧 HA core 无 DOORBELL 枚举时静默 fallback 到 OCCUPANCY。
    _attr_device_class = getattr(
        BinarySensorDeviceClass, "DOORBELL", BinarySensorDeviceClass.OCCUPANCY,
    )
    _attr_icon = "mdi:bell-ring"

    def __init__(self, entry_id: str) -> None:
        super().__init__(entry_id, "ring")

    @property
    def is_on(self) -> bool:
        return bool(self._entry_data().get("ring", False))


class DooraccessOnlineSensor(_BaseSensor):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, entry_id: str) -> None:
        super().__init__(entry_id, "online")

    @property
    def is_on(self) -> bool:
        return bool(self._entry_data().get("online", False))
