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
}

# Dispatcher signals (entity-internal)
SIGNAL_STATE_UPDATE = f"{DOMAIN}_state_update"
SIGNAL_UNLOCK_TRANSIENT = f"{DOMAIN}_unlock_transient"

# Auto-clear ring sensor + last_ring_from cache N seconds after last ring push.
# v0.1.5: 5 → 60 to align with daemon ring window (人类反应时间足够 + 与原 daemon
# ring buffer TTL 一致；HA UI 在 60s 内显示"呼叫中"让用户按"室内机开门"按钮）。
RING_AUTO_CLEAR_SECONDS = 60

# Auto-hangup default delay after a successful unlock (when switch.auto_hangup is on).
# 等价 v0.1 daemon `automation.hangup=2`。
AUTO_HANGUP_DELAY_SECONDS = 2
