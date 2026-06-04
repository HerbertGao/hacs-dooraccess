"""DoorAccess lock entity (v0.3.1 unlock-as-lock-entity；v0.3.2 transient state fix).

替代 v0.3.0 的 `button.unlock`（室内机开门）+ `button.unlock_outdoor`（室外机开门）。
合二为一作 1 个 `lock.dooraccess_unlock` entity（"门禁" / "Door access"）。

行为模型（v0.3.2 fix-hacs-lock-entity-state-stuck-unlocking）：

  - Momentary unlock：默认 `_attr_is_locked = True`；wire 成功后 transient 翻转
    unlocked → MOMENTARY_UNLOCK_SECONDS（2s）→ locked。这是 HA 标准 momentary
    lock 模式（社区 August / Wyze / ZHA momentary 同模式），让 HomeKit Lock
    Mechanism Service 的 lockCurrentState 实际更新到 UNSECURED 再回 SECURED，
    Lock tile 才能退出 "正在解锁" transit 视觉状态。
  - v0.3.1 设计假设「`_attr_is_locked = True` 永远，HomeKit 自动 snap 回 locked」
    实测错——HA → HomeKit bridge 不会自动 snap，必须实际更新 lockCurrentState。
  - 两条 unlock 路径共享同一 transient 触发机制（dispatcher signal
    `SIGNAL_UNLOCK_TRANSIENT_<entry_id>`）：
      1. `lock.async_unlock`（HA service call / HomeKit 手动 tile）wire 成功后 dispatch
      2. daemon self-unlock 成功后回灌的 `event=unlock` push，`view.py` 收到后
         dispatch（formalize-daemon-auto-unlock v0.10.0；取代旧
         `switch.DooraccessAutoUnlockSwitch._on_ring` 路径，该路径已删除）
  - `async_unlock` fallback chain 选 `to=`：
      `entry_data["last_ring_from"]`（响铃 60s 窗口内）> `cfg.stations[0]`
  - wire 失败或无目标 → raise HomeAssistantError；HA service caller / HomeKit
    看到失败状态（v0.3.1 review fix #1：之前吞 Exception 让 HomeKit 误以为
    开门成功）。失败路径**不**触发 transient（lock state 保持 locked）。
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
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later

from .api import DooraccessAPI
from .button import _check_unlock_response
from .const import DOMAIN, SIGNAL_UNLOCK_TRANSIENT

_LOGGER = logging.getLogger(__name__)

# Momentary unlock window. 电控锁瞬时开门 < 1s；2s 给 HomeKit Lock tile +
# Lovelace UI 充足时间显示 unlocked 后 snap 回 locked。硬编码不暴露给用户配
# （design.md 决策 2：电控锁物理参数不该是 HACS 决策层）。
MOMENTARY_UNLOCK_SECONDS = 2.0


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
    """Single 「门禁」 lock entity. Momentary unlock: transient unlocked 2s → locked."""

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
        self._restore_unsub: Any = None

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry_id)},
            name="DoorAccess",
            manufacturer="anjubao",
            model="dooraccess-go replica",
        )

    async def async_added_to_hass(self) -> None:
        # 订阅两条 unlock 路径共享的 transient 触发 signal。
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_UNLOCK_TRANSIENT}_{self._entry_id}",
                self._on_transient,
            )
        )

    async def async_will_remove_from_hass(self) -> None:
        # entity unload 时若有 pending restore timer 必须 cancel 防 leak
        # （否则 timer fire 时 self 已经 detached，async_write_ha_state 会触发
        # framework warning，且持有 self 引用阻止 GC 直到 timer fire）。
        if self._restore_unsub is not None:
            self._restore_unsub()
            self._restore_unsub = None

    @callback
    def _on_transient(self) -> None:
        """Trigger transient unlocked → MOMENTARY_UNLOCK_SECONDS → locked.

        两个 producer：lock.async_unlock + view.py 收 daemon event=unlock。重复
        dispatch（momentary 窗口内）会 cancel 旧 timer 重新 schedule，最终只一次 restore。
        """
        # 重入：cancel 旧 timer（若有），再 schedule 新的。
        if self._restore_unsub is not None:
            self._restore_unsub()
            self._restore_unsub = None
        self._attr_is_locked = False
        self.async_write_ha_state()
        self._restore_unsub = async_call_later(
            self.hass, MOMENTARY_UNLOCK_SECONDS, self._restore_locked
        )

    @callback
    def _restore_locked(self, _now: Any) -> None:
        self._restore_unsub = None
        self._attr_is_locked = True
        self.async_write_ha_state()

    async def async_unlock(self, **kwargs: Any) -> None:
        """Trigger door unlock; on success dispatch transient signal.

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

        wire 成功后 dispatch SIGNAL_UNLOCK_TRANSIENT_<entry_id>，entity
        `_on_transient` 回调统一执行 unlocked → 2s → locked transient 翻转
        （v0.3.2 fix）。失败路径**不**触发 transient——lock state 保持 locked。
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
        # formalize-daemon-auto-unlock (v0.10.0)：auto-hangup 改由 daemon 驱动
        # （self-unlock 成功后 daemon 自发外机目标 req=708），HACS 不再在手动
        # unlock 成功后 schedule bye。
        # v0.3.2：wire 成功后通知 lock entity 自身（同一 instance 也订阅了 signal）
        # 触发 transient 翻转。auto_unlock 路径走同一 signal。
        async_dispatcher_send(
            self.hass, f"{SIGNAL_UNLOCK_TRANSIENT}_{self._entry_id}"
        )
