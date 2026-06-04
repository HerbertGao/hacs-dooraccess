"""DoorAccess switch platform: auto_unlock + auto_hangup remote controls.

formalize-daemon-auto-unlock (v0.10.0): the daemon is the single source of truth
(SoT) for ring-triggered self-unlock and auto-hangup. These two switches are
rewritten from "HACS does the work" into **remote controls**:

  - switch.dooraccess_auto_unlock / auto_hangup `async_turn_on/off` → call
    daemon `POST /auto_unlock` / `POST /auto_hangup {"on": <bool>}`. The daemon
    persists the flag to /etc/dooraccess-go/automation.state and executes
    self-unlock / hangup itself. HACS no longer listens to ring or schedules bye
    (the `_on_ring` self-unlock path + ring listener are removed → no double
    trigger; execution lives only in the daemon).
  - On startup / reload the switch GETs the daemon flag (`GET /automation`,
    dedicated path) and reflects it. The daemon value wins (no RestoreEntity
    self-store, which could diverge from daemon-persisted truth).

Availability / convergence (push-latch model, no polling — see spec):
  - GET on startup fails / times out → switch shows `unavailable`
    (`_attr_available = False`); never assume off/on.
  - Convergence after the daemon becomes reachable again:
      ① daemon restart → daemon pushes `event=automation_state` → switch
         converges directly (SIGNAL_AUTOMATION_STATE carries the bools).
      ② any later daemon→HA push → switch re-GETs `/automation` to exit
         unavailable (subscribe SIGNAL_STATE_UPDATE, which view.py dispatches on
         every push; unlike binary_sensor.online which is written straight into
         the cache by view.py, the switch has no such write and must re-GET).
      ③ integration reload.
  - Known limitation (safety side): pure warm recovery (daemon NOT restarted, so
    no automation_state push, and no other push in the meantime) keeps the switch
    `unavailable` until the next push / reload. Accepted: a non-restarted daemon
    means its flag is unchanged and door behavior stays correct; only switch
    visibility/operability is affected. No daemon health-poll coordinator is
    added (out of scope; existing `online` sensor is also push-latch, not poll).

Multi-entry isolation: each switch reads/writes only its own entry's daemon via
the entry-scoped api instance.
"""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import DooraccessAPI
from .const import DOMAIN, SIGNAL_AUTOMATION_STATE, SIGNAL_STATE_UPDATE

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    api: DooraccessAPI = data["api"]

    async_add_entities([
        DooraccessAutoUnlockSwitch(entry.entry_id, api),
        DooraccessAutoHangupSwitch(entry.entry_id, api),
    ])


class _BaseFlagSwitch(SwitchEntity):
    """Remote control for one daemon automation flag (daemon is SoT).

    Subclasses set `_flag_key` ("auto_unlock" / "auto_hangup") and implement
    `_call_set(on)` to hit the matching POST endpoint.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _flag_key: str = ""

    def __init__(self, entry_id: str, api: DooraccessAPI, kind: str) -> None:
        self._entry_id = entry_id
        self._api = api
        self._kind = kind
        self._attr_unique_id = f"{entry_id}_{kind}"
        self._attr_translation_key = kind
        # Until the first successful GET /automation, the daemon value is
        # unknown → unavailable (never assume off/on).
        self._attr_available = False
        self._attr_is_on = False

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry_id)},
            name="DoorAccess",
            manufacturer="anjubao",
            model="dooraccess-go replica",
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # ② any later daemon→HA push → re-GET /automation to exit unavailable.
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_STATE_UPDATE}_{self._entry_id}",
                self._on_any_push,
            )
        )
        # ① daemon restart → automation_state push carries the bools directly.
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_AUTOMATION_STATE}_{self._entry_id}",
                self._on_automation_state,
            )
        )
        # ③ startup / reload GET (daemon SoT).
        await self._refresh_from_daemon()

    async def _refresh_from_daemon(self) -> None:
        """GET /automation and reflect this switch's flag; on failure → unavailable."""
        try:
            resp = await self._api.get_automation()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "dooraccess %s: GET /automation failed, marking unavailable: %s",
                self._kind, exc,
            )
            self._attr_available = False
            self.async_write_ha_state()
            return
        # GET /automation returns real JSON bools (unlike the push path's string
        # "true"/"false") — use them directly.
        value = bool(resp.get(self._flag_key, False)) if isinstance(resp, dict) else False
        self._attr_is_on = value
        self._attr_available = True
        self.async_write_ha_state()

    @callback
    def _on_any_push(self) -> None:
        # Re-GET on every push so a previously-unavailable switch recovers.
        self.hass.async_create_task(self._refresh_from_daemon())

    @callback
    def _on_automation_state(self, flags: dict) -> None:
        # Push-carried bools (already coerced in view.py) → converge directly.
        self._attr_is_on = bool(flags.get(self._flag_key, False))
        self._attr_available = True
        self.async_write_ha_state()

    async def _call_set(self, on: bool) -> dict:  # pragma: no cover - overridden
        raise NotImplementedError

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

    async def _set(self, on: bool) -> None:
        try:
            resp = await self._call_set(on)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.error(
                "dooraccess %s: POST set %s failed: %s", self._kind, on, exc
            )
            self._attr_available = False
            self.async_write_ha_state()
            return
        # daemon echoes the new flag value; trust the daemon (SoT). Falls back to
        # the requested `on` if the field is missing.
        value = resp.get(self._flag_key, on) if isinstance(resp, dict) else on
        self._attr_is_on = bool(value)
        self._attr_available = True
        self.async_write_ha_state()


class DooraccessAutoUnlockSwitch(_BaseFlagSwitch):
    _attr_icon = "mdi:lock-open-check"
    _flag_key = "auto_unlock"

    def __init__(self, entry_id: str, api: DooraccessAPI) -> None:
        super().__init__(entry_id, api, "auto_unlock")

    async def _call_set(self, on: bool) -> dict:
        return await self._api.auto_unlock(on)


class DooraccessAutoHangupSwitch(_BaseFlagSwitch):
    _attr_icon = "mdi:phone-hangup"
    _flag_key = "auto_hangup"

    def __init__(self, entry_id: str, api: DooraccessAPI) -> None:
        super().__init__(entry_id, api, "auto_hangup")

    async def _call_set(self, on: bool) -> dict:
        return await self._api.auto_hangup(on)
