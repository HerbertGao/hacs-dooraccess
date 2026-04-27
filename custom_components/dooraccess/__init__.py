"""DoorAccess integration: HA front-end for the dooraccess-go daemon."""
from __future__ import annotations

import asyncio
import logging

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .api import DooraccessAPI, DooraccessHTTPError
from .const import (
    API_URL_TEMPLATE,
    CONF_ACCESS_TOKEN,
    CONF_HOST,
    CONF_PATH_ID,
    CONF_PORT,
    CONF_REFRESH_TOKEN_ID,
    DOMAIN,
    PLATFORMS,
    SIGNAL_STATE_UPDATE,
)
from .view import DooraccessPushView, DooraccessStreamProxyView

_LOGGER = logging.getLogger(__name__)

# HTTP statuses where a setup retry might succeed. 5xx 是 daemon 临时故障，
# 408/504 是上游超时，509 是过载——HA 带退避重试是合理的。其它 4xx（400/401/
# 403/404）属于配置/路径错误，重试不会自愈，走 degrade 分支。
_RETRYABLE_HTTP_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504, 509})


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    hass.data.setdefault(DOMAIN, {})
    # v0.3.0 review v4：注册全局视频流代理 view（per-entry path_id capability
    # 在 URL pattern 里区分；同一 view 实例可服务所有 config entries）。
    # HomeAssistantView 没有显式 unregister 接口；register 一次跟着 HA 进程
    # 生命周期常驻是 HA 官方推荐做法。
    hass.http.register_view(DooraccessStreamProxyView(hass))
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    host: str = entry.data[CONF_HOST]
    port: int = entry.data[CONF_PORT]
    path_id: str = entry.data[CONF_PATH_ID]
    access_token: str = entry.data[CONF_ACCESS_TOKEN]

    api = DooraccessAPI(hass, host, port)

    view = DooraccessPushView(hass, entry.entry_id, path_id)
    hass.http.register_view(view)

    # v0.3.0 add-video-forward §13.1：探活时拿 daemon /info 缓存视频能力 +
    # outdoor stations 列表。camera platform setup 据此决定 entity 数量与
    # available 状态。
    #
    # 错误处理（v0.3.0 修复 Codex finding #1，二次修复 review v2）：
    #   - 连接错误（daemon 不可达 / 超时）→ raise ConfigEntryNotReady，HA 会带
    #     退避重试 setup；ring/unlock 由 _handshake 异步起，这里失败不会让 HACS
    #     永久卡在"无 camera entity"状态（v0.3.0 之前的 bug）。
    #   - HTTP 5xx / 408 / 504（daemon 暂态 / 启动中 / 上游超时）→ 同样走
    #     ConfigEntryNotReady（review v2 finding #1：之前被 generic Exception
    #     吞成空 info，camera 永远空 entity）。
    #   - HTTP 4xx (400/401/403/404) → 退化（路径或鉴权错，重试不会变好）。
    #   - 200 + 损坏 JSON / 其它解析错误 → 退化。
    video_forward_supported = False
    video_format = "flv"
    outdoor_stations: list[str] = []
    try:
        info = await api.get_info()
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        raise ConfigEntryNotReady(
            f"dooraccess daemon at {host}:{port} unreachable: {exc}"
        ) from exc
    except DooraccessHTTPError as exc:
        if exc.status in _RETRYABLE_HTTP_STATUSES:
            raise ConfigEntryNotReady(
                f"dooraccess daemon at {host}:{port} returned HTTP {exc.status}; "
                f"will retry"
            ) from exc
        # 非 retryable 4xx：路径错 / 不是 dooraccess-go / 鉴权错 —— 重试无益，降级
        _LOGGER.warning(
            "dooraccess: get_info on setup got non-retryable HTTP %d, degrading: %s",
            exc.status,
            exc,
        )
        info = {}
    except Exception as exc:  # noqa: BLE001
        # 200 + malformed JSON / 其它非连接错误 —— 退化但不阻塞 setup
        _LOGGER.warning("dooraccess: get_info on setup degraded: %s", exc)
        info = {}

    try:
        video_block = info.get("video") or {}
        video_forward_supported = bool(video_block.get("forward_supported", video_block.get("forward", False)))
        video_format = str(video_block.get("format") or "flv")
        for st in info.get("outdoor_stations") or []:
            sip = st.get("sip") if isinstance(st, dict) else None
            if sip:
                outdoor_stations.append(sip)
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("dooraccess: parse get_info response failed: %s", exc)

    hass.data[DOMAIN][entry.entry_id] = {
        "api": api,
        "view": view,
        "host": host,
        "port": port,
        "path_id": path_id,
        "ring": False,
        "online": False,
        # v0.1.5 decouple-automation: 缓存最近一次响铃的外机 URI（60s TTL）。
        # 室内机开门按钮 available property 看这个；空 = 按钮 unavailable。
        "last_ring_from": "",
        # auto_hangup switch 状态镜像（switch entity 切换时同步），button.async_press 读它
        # 决定 unlock 成功后是否 schedule bye。
        "auto_hangup_on": False,
        # v0.3.0 add-video-forward：camera platform 用
        "video_forward_supported": video_forward_supported,
        "video_format": video_format,
        "outdoor_stations": outdoor_stations,
    }

    api_path = API_URL_TEMPLATE.format(path_id=path_id)
    asyncio.create_task(_handshake(hass, entry.entry_id, api, api_path, access_token))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _handshake(
    hass: HomeAssistant,
    entry_id: str,
    api: DooraccessAPI,
    api_path: str,
    access_token: str,
) -> None:
    """POST event=doorlink to inject (api, token) into the daemon's state.yaml.

    From now on the daemon pushes to http://<ha>:<port><api_path> using
    `Authorization: Bearer <access_token>`, which HA validates against its
    auth registry.
    """
    try:
        result = await api.handshake(api_path, access_token)
        _LOGGER.info("dooraccess handshake OK: %s", result)
        data = hass.data.get(DOMAIN, {}).get(entry_id)
        if data is not None:
            data["online"] = True
            async_dispatcher_send(hass, f"{SIGNAL_STATE_UPDATE}_{entry_id}")
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("dooraccess handshake failed: %s", exc)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Revoke the LLT created at config time when the integration is removed."""
    if rid := entry.data.get(CONF_REFRESH_TOKEN_ID):
        token = hass.auth.async_get_refresh_token(rid)
        if token is not None:
            hass.auth.async_remove_refresh_token(token)
            _LOGGER.info("dooraccess: revoked refresh token %s", rid)
