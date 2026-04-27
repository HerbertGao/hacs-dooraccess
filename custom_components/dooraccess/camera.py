"""DoorAccess camera entities (v0.3.0 add-video-forward).

每个 cfg.outdoor_stations 一个 `camera.dooraccess_outdoor_<idx>` entity。

- `available` 跟 daemon `/info.video.forward_supported` —— 关 forward 时进 unavailable
- `device_class = DOORBELL` —— 让 HA homekit integration 自动识别为 HomeKit Doorbell
- `stream_source()` 返回 daemon `/video/<session>/stream.flv` URL —— HA stream
  component 用 ffmpeg backend 拉
- `async_camera_image()` 返 None —— 让 HA 走 _async_get_image_from_stream
  fallback（用 ffmpeg 从 stream_source 抓帧得到 JPEG）。daemon /snapshot.jpg
  在 v0.3.0 永远 503（hAP CPU 不够 H.264 → JPEG 解码）。
"""
from __future__ import annotations

import logging
from typing import Optional

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import DooraccessAPI
from .const import DOMAIN, SIGNAL_STATE_UPDATE

_LOGGER = logging.getLogger(__name__)

# `homeassistant.helpers.network.get_url` 自 HA 2021.x 起稳定；老 core 没有时
# fallback 到 `hass.config.internal_url / external_url`。NoURLAvailableError
# 同模块导出。
try:
    from homeassistant.helpers.network import (  # type: ignore[import-not-found]
        NoURLAvailableError,
        get_url,
    )

    _HAS_GET_URL = True
except ImportError:  # pragma: no cover
    _HAS_GET_URL = False

    class NoURLAvailableError(Exception):  # type: ignore[no-redef]
        """Fallback when homeassistant.helpers.network is unavailable."""


def _try_get_url(hass: HomeAssistant) -> Optional[str]:
    """Try `homeassistant.helpers.network.get_url` (internal-only); None on failure."""
    if _HAS_GET_URL:
        try:
            url = get_url(
                hass,
                allow_internal=True,
                allow_external=False,
                prefer_external=False,
            )
        except NoURLAvailableError:
            return None
    else:  # pragma: no cover - only on very old HA cores
        url = hass.config.internal_url or hass.config.external_url
    if not url:
        return None
    return url.rstrip("/")


def _resolve_ha_local_url(hass: HomeAssistant) -> Optional[str]:
    """Return a base URL guaranteed reachable by ffmpeg running on the HA host.

    v0.3.0 review v6 finding (high): in deployments with reverse-proxy +
    HTTPS-only / split DNS / hairpin NAT / self-signed TLS / no configured
    `internal_url`, `get_url(allow_internal=True)` either raises
    `NoURLAvailableError` or returns a URL the local ffmpeg process can't
    actually fetch (e.g. a public hostname behind a hairpin NAT). Result:
    camera entity looks configured but live view + snapshot fall over silently.

    Strategy:
    1. Prefer loopback `http://127.0.0.1:<server_port>` — by definition
       reachable from any process on the same host as HA, regardless of
       reverse proxy / DNS / NAT setup.
    2. If HA is configured HTTPS-only (`hass.http.use_ssl`), loopback over
       HTTPS would fail cert validation (CN won't be `127.0.0.1`). Try
       `get_url` first (may return a valid internal_url with proper cert),
       then fall back to `https://127.0.0.1:<server_port>` as last resort
       (logged with explicit warning by caller — likely fails ffmpeg cert check).
    3. Old HA cores or non-standard server config (no `hass.http.server_port`):
       fall back to `get_url` / `internal_url`.
    """
    try:
        http = hass.http
        server_port = getattr(http, "server_port", None)
        use_ssl = bool(getattr(http, "use_ssl", False))
    except AttributeError:
        server_port = None
        use_ssl = False

    if isinstance(server_port, int) and server_port > 0:
        if use_ssl:
            # HTTPS-only: prefer get_url (might be a valid internal_url with
            # matching cert); only fall back to https loopback as last resort.
            via_get_url = _try_get_url(hass)
            if via_get_url:
                return via_get_url
            return f"https://127.0.0.1:{server_port}"
        return f"http://127.0.0.1:{server_port}"

    # Server port not introspectable; fall back to helper.
    return _try_get_url(hass)

# 旧 HA core 没 CameraDeviceClass.DOORBELL；getattr fallback 到字符串字面量
# （HA homekit 集成识别 string 也工作）。
try:
    from homeassistant.components.camera import CameraDeviceClass
    _CAMERA_DOORBELL_CLASS = getattr(CameraDeviceClass, "DOORBELL", None)
except ImportError:  # pragma: no cover
    _CAMERA_DOORBELL_CLASS = None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    api: DooraccessAPI = data["api"]

    # v0.3.1 add-camera-gating-on-forward: forward=false 时根本不创建 entity。
    # v0.3.0 只在 entity 上 gate available 属性，导致 entity_registry 残留 +
    # HA frontend 在点击时拉 /api/camera_proxy_stream/...?token=undefined → 403。
    # 解决：把 gate 提前到 platform setup 入口，forward off 时 entity 不存在。
    if not data.get("video_forward_supported"):
        _LOGGER.info(
            "dooraccess: video.forward disabled, skipping camera platform "
            "(toggle cfg.video.forward=true on daemon + reload integration to enable)"
        )
        return

    stations: list[str] = data.get("outdoor_stations") or []
    if not stations:
        _LOGGER.info("dooraccess: no outdoor_stations, skipping camera platform")
        return

    entities: list[Camera] = []
    for idx, sip in enumerate(stations):
        entities.append(DooraccessOutdoorCamera(entry.entry_id, api, idx, sip))
    async_add_entities(entities)


class DooraccessOutdoorCamera(Camera):
    """One camera entity per outdoor station.

    `available` reflects daemon's video.forward_supported flag (cached at setup
    time + refreshed via SIGNAL_STATE_UPDATE).
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    if _CAMERA_DOORBELL_CLASS is not None:
        _attr_device_class = _CAMERA_DOORBELL_CLASS

    def __init__(self, entry_id: str, api: DooraccessAPI, idx: int, outdoor_sip: str) -> None:
        super().__init__()
        self._entry_id = entry_id
        self._api = api
        self._idx = idx
        self._outdoor = outdoor_sip
        self._attr_unique_id = f"{entry_id}_outdoor_{idx}_camera"
        # 单一翻译键 + placeholder：translations/<lang>.json 用 "外机摄像头 ({idx})"
        self._attr_translation_key = "outdoor"
        self._attr_translation_placeholders = {"idx": str(idx + 1)}
        # 当前 active session id（HACS 内部缓存；HA stream component 重新拉时更新）
        self._session_id: Optional[str] = None

    # === HA Camera contract ===

    @property
    def supported_features(self) -> CameraEntityFeature:
        # v0.3.0：仅支持 STREAM（live view）；snapshot 走 HA fallback
        return CameraEntityFeature.STREAM

    @property
    def available(self) -> bool:
        d = self.hass.data.get(DOMAIN, {}).get(self._entry_id, {})
        return bool(d.get("video_forward_supported"))

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._entry_id)},
            name="DoorAccess",
            manufacturer="anjubao",
            model="dooraccess-go replica",
        )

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

    async def stream_source(self) -> Optional[str]:
        """Return stream URL; HA stream component pulls it via ffmpeg.

        Each call (re-)starts a session via daemon POST /video/start; daemon
        idempotently reuses existing session for the same outdoor (refreshes TTL).

        v0.3.0 review v4 finding (high, SSRF-via-redirect): we return a URL
        pointing at HA's own `DooraccessStreamProxyView` instead of the
        daemon's URL. The proxy fetches with `allow_redirects=False` and pipes
        bytes — that way a malicious daemon can't redirect HA's ffmpeg
        fetcher to AWS metadata / internal admin endpoints / arbitrary
        external hosts. The `stream_url` returned by daemon is intentionally
        ignored for security: only `session_id` is used, and the proxy view
        re-derives the daemon URL server-side.

        We return an absolute URL `<ha_local_url>/api/dooraccess/<path_id>/stream/<sid>.<ext>`
        pointing at HA itself. HA's stream/ffmpeg pipeline treats stream_source
        as an ffmpeg input — relative paths get interpreted as local
        filesystem paths and fail (review v5 finding).

        v0.3.0 review v6 finding (high): we now validate `path_id`, format,
        and HA local URL **before** calling `video_start()` — previously a
        URL-resolution failure after a successful `video_start` would leak
        a daemon-side preview session that lingered until the 60s TTL,
        blocking subsequent attempts (409 conflict). If `video_start`
        succeeds but returns a malformed body, we now best-effort
        `video_stop` to release the session immediately.
        """
        if not self.available:
            return None

        # === 1. validate prerequisites BEFORE starting daemon session ===
        d = self.hass.data.get(DOMAIN, {}).get(self._entry_id, {})
        path_id = d.get("path_id")
        if not isinstance(path_id, str) or not path_id:
            _LOGGER.warning(
                "dooraccess camera %d: missing path_id in entry data; cannot build proxy URL",
                self._idx,
            )
            return None

        video_format = (d.get("video_format") or "flv").lower()
        if video_format not in ("flv", "mjpeg"):
            _LOGGER.warning(
                "dooraccess camera %d: video_format=%r unsupported; camera unavailable",
                self._idx,
                video_format,
            )
            return None

        ha_url = _resolve_ha_local_url(self.hass)
        if not ha_url:
            _LOGGER.error(
                "dooraccess camera %d: cannot resolve HA local URL "
                "(internal_url not configured); stream proxy unavailable",
                self._idx,
            )
            return None

        # === 2. only NOW start daemon session ===
        try:
            resp = await self._api.video_start(self._outdoor)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("dooraccess camera %d: video_start failed: %s", self._idx, exc)
            return None

        sess_id = resp.get("session_id") if isinstance(resp, dict) else None
        if not sess_id or not isinstance(sess_id, str):
            # Daemon returned a malformed response — stop the just-started
            # session best-effort so it doesn't leak until 60s TTL.
            _LOGGER.warning(
                "dooraccess camera %d: video_start returned malformed body %r; "
                "stopping session best-effort",
                self._idx,
                resp,
            )
            try:
                await self._api.video_stop(self._outdoor)
            except Exception as exc:  # noqa: BLE001
                _LOGGER.debug(
                    "dooraccess camera %d: best-effort video_stop after malformed start failed (ignored): %s",
                    self._idx,
                    exc,
                )
            return None
        self._session_id = sess_id

        return f"{ha_url}/api/dooraccess/{path_id}/stream/{sess_id}.{video_format}"

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> Optional[bytes]:
        """Return JPEG bytes for snapshot.

        Returning None (and supported_features=STREAM) makes HA fall back to
        _async_get_image_from_stream which uses ffmpeg on stream_source().
        """
        return None

    async def async_will_remove_from_hass(self) -> None:
        """Best-effort stop daemon-side video session on entity unload.

        v0.3.0 修复 Codex finding #2：之前 stream_source 起 session 后从不
        发 /video/stop，daemon 端 preview session 要等 60s TTL 自然过期。
        config_entry unload / reload / 删除外机配置都会走这条路径
        （HA async_unload_platforms 触发 entity removal）。
        """
        if not self._session_id:
            return
        try:
            await self._api.video_stop(self._outdoor)
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug(
                "dooraccess camera %d: video_stop on unload failed (ignored): %s",
                self._idx,
                exc,
            )
        finally:
            self._session_id = None
