"""DoorAccess buttons: 6 actions mapped to daemon events.

v0.1.5 decouple-automation:
  - "unlock" 是室内机开门，依赖最近一次响铃缓存（entry_data["last_ring_from"]）
    作为 to 参数；缓存为空时按钮 unavailable（HA UI 灰色 + tooltip "unavailable"）。
  - "unlock_outdoor" 直接用配置的外机 URI，永远 available。
  - 任意 unlock 成功后如果 entry_data["auto_hangup_on"] = True（switch.auto_hangup
    enabled），延迟 AUTO_HANGUP_DELAY_SECONDS 后自动调 api.bye()。
"""
from __future__ import annotations

import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later

from .api import DooraccessAPI
from .const import AUTO_HANGUP_DELAY_SECONDS, DOMAIN, SIGNAL_STATE_UPDATE
from homeassistant.helpers.dispatcher import async_dispatcher_connect

_LOGGER = logging.getLogger(__name__)

_ICONS = {
    "unlock": "mdi:lock-open",
    "unlock_outdoor": "mdi:door-open",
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

    entities: list[ButtonEntity] = [
        DooraccessUnlockIndoorButton(entry.entry_id, api, monitor),
    ]
    for kind in ("unlock_outdoor", "bye", "elev_permit", "elev_up", "elev_down"):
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
            if kind == "unlock_outdoor":
                resp = await self._api.unlock(self._monitor, self._outdoor)
                _LOGGER.info("dooraccess press %s -> %s", kind, resp)
                _maybe_schedule_auto_hangup(self.hass, self._entry_id, self._api, self._monitor, resp)
            elif kind == "bye":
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


class DooraccessUnlockIndoorButton(ButtonEntity):
    """Indoor-station unlock button (v0.1.5).

    available iff entry_data["last_ring_from"] is non-empty (i.e. within the 60s ring window).
    On press: send unlock with `to` = last_ring_from. After success, optionally schedule bye
    if auto_hangup switch is on.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry_id: str, api: DooraccessAPI, monitor: str) -> None:
        self._entry_id = entry_id
        self._api = api
        self._monitor = monitor
        self._attr_unique_id = f"{entry_id}_unlock"
        self._attr_translation_key = "unlock"
        self._attr_icon = _ICONS["unlock"]

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry_id)},
            name="DoorAccess",
            manufacturer="anjubao",
            model="dooraccess-go replica",
        )

    @property
    def available(self) -> bool:
        d = self.hass.data.get(DOMAIN, {}).get(self._entry_id, {})
        return bool(d.get("last_ring_from"))

    async def async_added_to_hass(self) -> None:
        # 订阅 state-update 信号让 UI 在 ring 缓存变化时及时刷新 availability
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

    async def async_press(self) -> None:
        d = self.hass.data.get(DOMAIN, {}).get(self._entry_id, {})
        last_ring_from = d.get("last_ring_from", "")
        if not last_ring_from:
            _LOGGER.warning("dooraccess unlock_indoor: no recent ring, ignoring press")
            return
        try:
            resp = await self._api.unlock(self._monitor, last_ring_from)
            _LOGGER.info("dooraccess press unlock (indoor) -> %s", resp)
            _maybe_schedule_auto_hangup(self.hass, self._entry_id, self._api, self._monitor, resp)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.error("dooraccess press unlock (indoor) failed: %s", exc)
            raise


def _maybe_schedule_auto_hangup(
    hass: HomeAssistant,
    entry_id: str,
    api: DooraccessAPI,
    monitor: str,
    unlock_resp,
) -> None:
    """If auto_hangup switch is on AND unlock succeeded, schedule a bye after AUTO_HANGUP_DELAY_SECONDS.

    `unlock_resp` is the daemon's HTTP body (string or dict); success criterion is loose
    because v0.1.6 daemon returns numeric "0" string and v0.1.5 daemon returns "操作成功".
    Conservative: skip auto-hangup unless we can confirm result==0 / 成功 keyword.
    """
    d = hass.data.get(DOMAIN, {}).get(entry_id, {})
    if not d.get("auto_hangup_on"):
        return

    # 解析 unlock_resp 判断成功 —— 保守：未识别格式时不触发（避免误挂）
    success = False
    if isinstance(unlock_resp, dict):
        success = unlock_resp.get("result") == 0
    elif isinstance(unlock_resp, str):
        success = unlock_resp.strip() in ("0", "操作成功")
    if not success:
        return

    @callback
    def _do_bye(_now) -> None:
        hass.async_create_task(_safe_bye(api, monitor))

    async_call_later(hass, AUTO_HANGUP_DELAY_SECONDS, _do_bye)


async def _safe_bye(api: DooraccessAPI, monitor: str) -> None:
    try:
        await api.bye(monitor)
        _LOGGER.info("dooraccess auto_hangup: bye sent")
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("dooraccess auto_hangup: bye failed: %s", exc)
