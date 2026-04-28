"""DoorAccess switch platform: auto_unlock + auto_hangup user-preference toggles.

v0.1.5 decouple-automation 把 daemon `automation.unlock` / `automation.hangup` 删除后
对应的"门铃响→自动开门""开门后自动挂断"业务能力搬到 HA 端用户偏好开关：

  - switch.dooraccess_auto_unlock：on 时监听 dooraccess_ring event，立即调
    api.unlock(monitor, event.data["from"]) 触发室内机开门（等价 v0.1
    daemon `automation.unlock=0`）。off 时 unsubscribe，不响应。
  - switch.dooraccess_auto_hangup：仅同步状态到 entry_data["auto_hangup_on"]，
    button.async_press 在 unlock 成功后读它决定是否 schedule bye（按
    AUTO_HANGUP_DELAY_SECONDS 延迟）。

两个开关默认 off（与 v0.1 默认 unlock=-1 一致），状态用 RestoreEntity 持久化。
多 entry 隔离：auto_unlock listener 检查 event.data["entry_id"] == 自己的。
"""
from __future__ import annotations

import logging
from typing import Any, Callable

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .api import DooraccessAPI
from .const import DOMAIN, EVENT_RING, SIGNAL_UNLOCK_TRANSIENT

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    api: DooraccessAPI = data["api"]

    # monitor 从 daemon /info 读（v0.2.0+ 与 button.py 同源）；失败时给空字符串，
    # auto_unlock 触发时会失败但不 crash。
    try:
        info = await api.get_info()
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("dooraccess: switch get_info failed (using empty defaults): %s", exc)
        info = {}
    monitor = info.get("monitor", "")

    async_add_entities([
        DooraccessAutoUnlockSwitch(entry.entry_id, api, monitor),
        DooraccessAutoHangupSwitch(entry.entry_id),
    ])


class _BaseSwitch(SwitchEntity, RestoreEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry_id: str, kind: str) -> None:
        self._entry_id = entry_id
        self._kind = kind
        self._attr_unique_id = f"{entry_id}_{kind}"
        self._attr_translation_key = kind

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry_id)},
            name="DoorAccess",
            manufacturer="anjubao",
            model="dooraccess-go replica",
        )


class DooraccessAutoUnlockSwitch(_BaseSwitch):
    _attr_icon = "mdi:lock-open-check"

    def __init__(self, entry_id: str, api: DooraccessAPI, monitor: str) -> None:
        super().__init__(entry_id, "auto_unlock")
        self._api = api
        self._monitor = monitor
        self._attr_is_on = False
        self._unsub_listener: Callable[[], None] | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # RestoreEntity：恢复上次状态；如恢复后是 on，立即注册 ring listener
        last = await self.async_get_last_state()
        if last is not None and last.state == "on":
            self._attr_is_on = True
            self._register_listener()

    async def async_will_remove_from_hass(self) -> None:
        self._unregister_listener()

    async def async_turn_on(self, **kwargs: Any) -> None:
        if self._attr_is_on:
            return
        self._attr_is_on = True
        self._register_listener()
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        if not self._attr_is_on:
            return
        self._attr_is_on = False
        self._unregister_listener()
        self.async_write_ha_state()

    def _register_listener(self) -> None:
        if self._unsub_listener is not None:
            return
        self._unsub_listener = self.hass.bus.async_listen(EVENT_RING, self._on_ring)
        _LOGGER.info("dooraccess auto_unlock: listener registered")

    def _unregister_listener(self) -> None:
        if self._unsub_listener is not None:
            self._unsub_listener()
            self._unsub_listener = None
            _LOGGER.info("dooraccess auto_unlock: listener unregistered")

    async def _on_ring(self, event: Event) -> None:
        # multi-entry 隔离：只响应自己 entry_id 的 ring
        if event.data.get("entry_id") != self._entry_id:
            return
        from_uri = event.data.get("from", "")
        if not from_uri:
            _LOGGER.warning("dooraccess auto_unlock: ring without 'from' field, skipped")
            return
        try:
            resp = await self._api.unlock(self._monitor, from_uri)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.error("dooraccess auto_unlock: unlock failed: %s", exc)
            return
        # v0.3.1 review v4 fix：daemon HTTP 200 + 非零 result 是业务级失败
        # （silent FIN / 外机离线 / state machine 拒绝 / 协议错 / wire 超时 等），
        # 之前直接 _LOGGER.info 当成功记录让用户无视 — 现 ERROR 级别 surface
        # 失败给 HA logs，且不调度 auto_hangup（避免在未开门的 session 上挂断）。
        # 这是 fire-and-forget callback 不能 raise（会 crash dispatcher
        # signal handler）—— 所以用 ERROR log 替代 lock.py 的 HomeAssistantError。
        from .button import _check_unlock_response, _maybe_schedule_auto_hangup  # 避免顶层循环 import
        ok, diag = _check_unlock_response(resp)
        if not ok:
            _LOGGER.error(
                "dooraccess auto_unlock: daemon refused unlock(%s): %s",
                from_uri, diag,
            )
            return
        _LOGGER.info("dooraccess auto_unlock: unlock(%s) -> %s", from_uri, resp)
        # v0.3.2 fix-hacs-lock-entity-state-stuck-unlocking：auto_unlock 路径
        # 必须 dispatch SIGNAL_UNLOCK_TRANSIENT 让 lock entity transient 翻转
        # （否则 HomeKit Lock tile + Lovelace 看不到 ring 自动开门的反映）。
        # 与 lock.async_unlock 路径共享同一 signal handler。
        async_dispatcher_send(
            self.hass, f"{SIGNAL_UNLOCK_TRANSIENT}_{self._entry_id}"
        )
        # auto_hangup 钩子由 button._maybe_schedule_auto_hangup 处理 button 路径，
        # auto_unlock 路径同样需要 schedule bye 如果 hangup switch 也开。
        d = self.hass.data.get(DOMAIN, {}).get(self._entry_id, {})
        if d.get("auto_hangup_on"):
            _maybe_schedule_auto_hangup(self.hass, self._entry_id, self._api, self._monitor, resp)


class DooraccessAutoHangupSwitch(_BaseSwitch):
    _attr_icon = "mdi:phone-hangup"

    def __init__(self, entry_id: str) -> None:
        super().__init__(entry_id, "auto_hangup")
        self._attr_is_on = False

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == "on":
            self._attr_is_on = True
            self._sync_to_entry_data(True)

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._attr_is_on = True
        self._sync_to_entry_data(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._attr_is_on = False
        self._sync_to_entry_data(False)
        self.async_write_ha_state()

    def _sync_to_entry_data(self, value: bool) -> None:
        d = self.hass.data.get(DOMAIN, {}).get(self._entry_id)
        if d is not None:
            d["auto_hangup_on"] = value
