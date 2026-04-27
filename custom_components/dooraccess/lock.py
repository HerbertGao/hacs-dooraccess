"""DoorAccess lock entity (v0.3.1 unlock-as-lock-entity).

替代 v0.3.0 的 `button.unlock`（室内机开门）+ `button.unlock_outdoor`（室外机开门）。
合二为一作 1 个 `lock.dooraccess_unlock` entity（"门禁" / "Door access"）。

行为模型（design.md 决策 1+2+4）：
  - `_attr_is_locked = True` 永远（电控锁瞬时开门后立即复位的物理事实）
  - `async_unlock` fallback chain 选 `to=`：
      `entry_data["last_ring_from"]`（响铃 60s 窗口内）> `cfg.stations[0]`
  - wire 成功 lock state 不变；HomeKit 看到 unlock 命令成功后 snap 回 locked
  - wire 失败或无目标 → raise HomeAssistantError；HA service caller / HomeKit
    看到失败状态（v0.3.1 review fix #1：之前吞 Exception 让 HomeKit 误以为
    开门成功）
  - `unique_id = f"{entry_id}_unlock"` 与 v0.3.0 button.unlock 同名，但因 HA
    entity_registry key 是 `(domain, platform, unique_id)`，cross-domain 不会
    自动迁移——v0.3.1 不实现迁移逻辑，旧 button.dooraccess_unlock /
    button.dooraccess_unlock_outdoor entry 升级后变 orphan（HA UI 标记
    "未提供"），用户手动删除即可；customization (name/icon/area/disabled)
    在新 lock entity 上重新设置（详见 CHANGELOG Migration 段）

HomeKit 映射：lock domain → HomeKit Lock Mechanism Service（Lock tile，
不是 v0.3.0 button → Outlet 误映射）。
"""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.lock import LockEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import DooraccessAPI
from .button import _check_unlock_response, _maybe_schedule_auto_hangup
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    api: DooraccessAPI = data["api"]

    try:
        info = await api.get_info()
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("dooraccess lock setup: get_info failed (using empty defaults): %s", exc)
        info = {}

    monitor = info.get("monitor", "")
    outdoor_stations = info.get("outdoor_stations") or []
    outdoor_default = outdoor_stations[0]["sip"] if outdoor_stations else ""

    async_add_entities([
        DooraccessUnlockLock(entry.entry_id, api, monitor, outdoor_default),
    ])


class DooraccessUnlockLock(LockEntity):
    """Single 「门禁」 lock entity. Permanently is_locked=True; momentary unlock."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_is_locked = True
    _attr_translation_key = "unlock"

    def __init__(
        self,
        entry_id: str,
        api: DooraccessAPI,
        monitor: str,
        outdoor_default: str,
    ) -> None:
        self._entry_id = entry_id
        self._api = api
        self._monitor = monitor
        self._outdoor_default = outdoor_default
        self._attr_unique_id = f"{entry_id}_unlock"

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry_id)},
            name="DoorAccess",
            manufacturer="anjubao",
            model="dooraccess-go replica",
        )

    async def async_unlock(self, **kwargs: Any) -> None:
        """Trigger door unlock. Permanently is_locked=True semantically.

        Fallback chain for `to=` parameter:
          1. `entry_data["last_ring_from"]` (60s ring window)
          2. `cfg.stations[0]` (configured default)

        Failure modes raise `HomeAssistantError` so HA service caller /
        HomeKit reflect the failure (review fix #1: previously swallowed
        Exception → HomeKit reported success on silent failures):
          - 无 last_ring_from 且无配置默认外机
          - api.unlock() 抛异常（daemon 不可达 / 拒绝 / 超时 / 协议错）
          - daemon 返 HTTP 200 + `{"result": <非零>}`（业务级失败：silent FIN /
            外机离线 / ring state machine 拒绝 / unsupported / wire 超时 等）；
            review v3 fix：之前仅 catch 异常，HTTP 200 + 非零 result 被当作成功
            让 HomeKit Lock tile 误显示开门成功

        wire 成功时 lock state 不变（HomeKit 看 unlock command 完成即 snap 回 locked）。
        """
        d = self.hass.data.get(DOMAIN, {}).get(self._entry_id, {})
        last_ring = d.get("last_ring_from") or ""
        target = last_ring or self._outdoor_default
        if not target:
            raise HomeAssistantError(
                "dooraccess: no recent ring + no configured outdoor; "
                "cannot determine which door to unlock"
            )
        try:
            resp = await self._api.unlock(self._monitor, target)
        except Exception as exc:  # noqa: BLE001
            raise HomeAssistantError(
                f"dooraccess unlock wire failed: {exc}"
            ) from exc
        # v0.3.1 review v3 fix：daemon HTTP 200 + 非零 result 是业务级失败
        # （silent FIN / 外机离线 / state machine 拒绝 / 协议错 / wire 超时 等）。
        # 必须抛 HomeAssistantError 让 HA service caller + HomeKit Lock tile
        # 反馈失败，否则用户看 tile snap 回 locked 误以为开门成功了。
        # v0.3.1 review v4 fix：抽 `_check_unlock_response` 共享 helper，让
        # `switch.DooraccessAutoUnlockSwitch._on_ring` 也能复用同一套校验
        # （之前 auto_unlock 路径仍然把 HTTP 200 + 非零 result 当作成功）。
        ok, diag = _check_unlock_response(resp)
        if not ok:
            raise HomeAssistantError(
                f"dooraccess unlock refused by daemon (target={target}): {diag}"
            )
        _LOGGER.info(
            "dooraccess lock.unlock -> %s (target=%s, source=%s)",
            resp,
            target,
            "ring" if last_ring else "default",
        )
        _maybe_schedule_auto_hangup(
            self.hass, self._entry_id, self._api, self._monitor, resp
        )
        # is_locked 保持 True；HomeKit 看 unlock command 成功后 snap 回 locked
