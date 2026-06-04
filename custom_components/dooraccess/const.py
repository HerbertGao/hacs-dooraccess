"""Constants for the DoorAccess integration."""
from __future__ import annotations

DOMAIN = "dooraccess"

CONF_HOST = "host"
CONF_PORT = "port"
CONF_PATH_ID = "path_id"
CONF_NAME = "name"
CONF_REFRESH_TOKEN_ID = "refresh_token_id"
CONF_ACCESS_TOKEN = "access_token"

DEFAULT_PORT = 8080
DEFAULT_NAME = "DoorAccess"

API_URL_TEMPLATE = "/api/dooraccess/{path_id}"

PLATFORMS: list[str] = ["button", "binary_sensor", "switch", "camera", "lock"]

# HA event bus event names (user automations subscribe to these)
EVENT_RING = f"{DOMAIN}_ring"
EVENT_UNLOCK = f"{DOMAIN}_unlock"
EVENT_BYE = f"{DOMAIN}_bye"
EVENT_DIAGNOSIS = f"{DOMAIN}_diagnosis"
EVENT_RELOAD = f"{DOMAIN}_reload"
EVENT_DOORLINK = f"{DOMAIN}_doorlink"
EVENT_PERMIT = f"{DOMAIN}_permit"
EVENT_ACK = f"{DOMAIN}_ack"
EVENT_APPOINT = f"{DOMAIN}_appoint"
# formalize-daemon-auto-unlock: daemon pushes this on startup (after flag load)
# so HACS switches converge to the daemon SoT after a silent daemon respawn.
EVENT_AUTOMATION_STATE = f"{DOMAIN}_automation_state"

# Daemon event name → HA bus event name
EVENT_MAP = {
    "ring": EVENT_RING,
    "unlock": EVENT_UNLOCK,
    "bye": EVENT_BYE,
    "diagnosis": EVENT_DIAGNOSIS,
    "reload": EVENT_RELOAD,
    "doorlink": EVENT_DOORLINK,
    "permit": EVENT_PERMIT,
    "ack": EVENT_ACK,
    "appoint": EVENT_APPOINT,
    # automation_state is a brand-new daemon event; without this entry the
    # EVENT_MAP.get() gate in view.py would silently drop it before the branch.
    "automation_state": EVENT_AUTOMATION_STATE,
}

# Dispatcher signals (entity-internal)
SIGNAL_STATE_UPDATE = f"{DOMAIN}_state_update"
SIGNAL_UNLOCK_TRANSIENT = f"{DOMAIN}_unlock_transient"
# formalize-daemon-auto-unlock: carries the two automation flag bools from the
# daemon `event=automation_state` push to the switch entities. Payload is a
# dict {"auto_unlock": bool, "auto_hangup": bool} already coerced to real bools.
SIGNAL_AUTOMATION_STATE = f"{DOMAIN}_automation_state_update"

# Auto-clear ring sensor + last_ring_from cache N seconds after last ring push.
# v0.1.5: 5 → 60 to align with daemon ring window (人类反应时间足够 + 与原 daemon
# ring buffer TTL 一致；HA UI 在 60s 内显示"呼叫中"让用户按"室内机开门"按钮）。
RING_AUTO_CLEAR_SECONDS = 60
