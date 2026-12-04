# Changelog

hacs-dooraccess 版本变更记录。

格式：[Keep a Changelog](https://keepachangelog.com)。

## [0.5.0] - 2026-12-04 — dooraccess-rs 公开仓库与探活身份

自 [0.4.0] 以来已合并到 `main` 的用户可见变更（文档公开、品牌资源、探活收紧），manifest 版本此前仍为 0.4.0。

### Changed (BREAKING)

- **config_flow 探活**（PR #3）：`GET /info` 返回的 `daemon` 须为 **`dooraccess-rs`**。曾接受的 **`dooraccess-go` 不再通过**探活 / 新装配置流。已存在配置条目在**不**重新添加、**不**触发 reconfigure / 重跑探活前可继续运行；**dooraccess-rs v1.1.0+**（`GET /info` 上报 `daemon=dooraccess-rs`）应先升级本集成再新装或重配，否则会 `wrong_daemon`。

### Changed

- **公开文档与 `manifest.json` 元数据**（PR #2）：`documentation` / `issue_tracker` / `codeowners` 指向 **HerbertGao/hacs-dooraccess**；用户可见文案、CHANGELOG 示例与模块注释从 dooraccess-go 改为 dooraccess-rs；README 精简并增加与 dooraccess-rs 的 HTTP 能力对照（含 `PUT /hass` 等缺口说明）。
- **README 开篇**（PR #3）：不再与 xswxm/doorlink 对比； companion daemon 固定表述为 dooraccess-rs。
- **config_flow / strings / translations**：探活与配置步骤说明、`wrong_daemon` 等错误文案与 dooraccess-rs 身份一致（PR #2、#3）。

### Added

- **`custom_components/dooraccess/brand/`**（PR #1）：`icon.png` / `icon@2x.png`，供 Home Assistant **2026.3+** 本地集成品牌展示（logo 按 HA 约定回退到 icon）。
- **`.github/ISSUE_TEMPLATE/bug_report.yml`**（PR #2）：GitHub Bug 报告模板。

### Preserved

- **`EVENT_DOORLINK` / `EVENT_MAP["doorlink"]`** 及既有 `dooraccess_*` HA event 名称未改（自动化与 blueprint 兼容）。

### Migration（0.4.0 → 0.5.0）

- HACS / Marketplace 升级到 **0.5.0** 后，**新装**或**重新探活**须对接 `daemon=dooraccess-rs` 的守护进程。
- 仅升级集成、不重配：原 dooraccess-go 实例可暂维持；迁移到 dooraccess-rs 时同步升级本版本。

## [0.4.0] - 2026-06-05 — formalize-daemon-auto-unlock（Stage 2，switch 重写为遥控器）

**BREAKING**：`switch.dooraccess_auto_unlock` / `auto_hangup` 从「HACS 自己监听 ring 开锁 / schedule bye」**重写为 daemon flag 的遥控器**——daemon 成为自开锁/挂断的单一真相源（SoT）。**须与 dooraccess-rs（兼容 HTTP 契约）协同部署**：daemon 新 + HACS 旧（仍 `_on_ring`）过渡窗会双触发（外机二次 unlock 行为未定义），部署前确认 HACS 更新版就绪。

### Changed (BREAKING)

- **`switch.py` 完全重写为遥控器**：删 `_on_ring` 自开锁 + ring listener 注册 + `RestoreEntity` 自存；`async_turn_on/off` 改调 `api.auto_unlock(on)` / `api.auto_hangup(on)`（`POST /auto_unlock`/`/auto_hangup`）；`async_added_to_hass` GET 独立 path `/automation` 反映 daemon 真值（daemon SoT，非自存）。**双触发由代码消除**（执行只剩 daemon 一处）。
- **`button.py` 删 `_maybe_schedule_auto_hangup` / `_safe_bye`**（hangup 改 daemon 外机目标 req=708 驱动）；`lock.py` 删手动 unlock 成功后的 HACS-side hangup schedule（保留 `_check_unlock_response`）。

### Added

- **`api.py`**：`auto_unlock(on)` / `auto_hangup(on)`（POST，复用 `_post_json` → aiohttp `json=` 自动带 `application/json` Content-Type，匹配 daemon `requireJSONContentType`）+ `get_automation()`（GET 独立 path `/automation`，返两 JSON bool；**不**用 `/info`、**不**用同 path `GET /auto_unlock`——后者会撞 daemon httpx mux）。
- **`const.py` 新增 `EVENT_AUTOMATION_STATE` + `EVENT_MAP["automation_state"]`**（automation_state 是全新 daemon event，不加则 `view.py` 的 `EVENT_MAP.get()` gate 在分支前静默丢弃，收敛失效）+ `SIGNAL_AUTOMATION_STATE`。
- **`view.py`**：`event=unlock` → dispatch `SIGNAL_UNLOCK_TRANSIENT`（self-unlock 回灌翻 lock tile，**invariant：只翻 tile 不再调 unlock API**）；`event=automation_state` → dispatch `SIGNAL_AUTOMATION_STATE`，**push string 字段经 `== "true"` 显式转 bool**（避 `bool("false") == True` 陷阱；GET `/automation` 返真 JSON bool 直用——两路径类型不对称）。
- **switch 可用性（push-latch 收敛模型，无轮询）**：GET 失败 → `_attr_available=False`（unavailable，禁 assume off/on）；收敛口 ① daemon 重启收 `event=automation_state` push、② 任意后续 push 经 `SIGNAL_STATE_UPDATE` 回调 re-GET、③ reload。纯热恢复（daemon 未重启无 push）维持 unavailable 至下次 push/reload（已接受安全侧局限——flag 未变门禁行为正确）。

### Preserved

- `lock.async_unlock` 手动失败路径仍 raise `HomeAssistantError` + 保持 locked + 不 dispatch transient（回归不破）；`last_ring_from` 手动 unlock fallback chain 不动。

## [0.3.2] - Unreleased

v0.3.1 unlock-as-lock-entity 实测修复（HomeKit Lock tile 卡 "正在解锁"）。
daemon 端零代码改动；纯 HACS 修复。

### Fixed

- **`lock.dooraccess_unlock` HomeKit Lock tile 不再卡"正在解锁"**（change
  `fix-hacs-lock-entity-state-stuck-unlocking`）：v0.3.1 设计假设「`_attr_is_locked
  = True` 永远，HomeKit 看 unlock 命令完成即 snap 回 locked」实测错——HA →
  HomeKit bridge **不会自动 snap**，必须实际更新 `lockCurrentState`
  characteristic 才能让 Lock Mechanism Service tile 退出 transit 视觉状态。
  v0.3.2 改为 HA 标准 momentary lock 模式：unlock 成功后 transient 翻转
  `is_locked = False` + `async_write_ha_state()` → 2s 后 `is_locked = True`
  + `async_write_ha_state()`。HomeKit Lock tile 显示 "Unlocked" 1-2 秒后
  snap 回 "Locked"；HA Lovelace UI lock card 同步翻转；HA `state ==
  'unlocked'` automation trigger 现在能正确触发（之前 state 始终 'locked'）。
- **auto_unlock 路径（响铃自动开门）现在也触发 lock entity transient 翻转**：
  v0.1.5 decouple-automation 把 `switch.DooraccessAutoUnlockSwitch._on_ring`
  做成绕过 `lock.async_unlock` 直接调 `api.unlock()`——导致 ring 触发的自动
  开门，HomeKit Lock tile + Lovelace 完全看不到反映（用户不会主动报告，因为
  auto 路径无前台交互）。v0.3.2 通过 dispatcher signal `SIGNAL_UNLOCK_TRANSIENT`
  让两条 unlock 路径共享同一 transient 触发机制，行为完全一致。

### Changed

- **lock.py 行为模型 doc comment 全面修正**：清理 5 处 v0.3.1 错误描述
  （"`_attr_is_locked = True` 永远 / HomeKit 自动 snap 回 locked"），改成
  正确的 transient 翻转说明 + 经验教训（design.md 上下文段：未来
  lock-like entity 必须先读 HA homekit type_locks 验证 mapping）。

### Migration（v0.3.1 → v0.3.2）

- HACS UI 自动检查更新（或手动 git pull main）→ 升级。
- HA 重启 / reload integration 后即生效。
- daemon 端**不需要**重新部署（API 完全不变；v0.4.x daemon 任何版本兼容）。
- 行为变化对用户：
  - HomeKit Lock tile：unlock 后正确显示 "Unlocked" 1-2 秒 → snap 回 "Locked"（之前卡"正在解锁"无限期）
  - HA Lovelace lock card：实时显示状态翻转（之前一直 "Locked"）
  - HA automation 监听 `state == 'unlocked'`：现在能触发（之前 state 始终 'locked'，此类 automation 失效）

### Tests

无新增 pytest 单测（HACS 仓暂无 pytest 框架；与 v0.3.1 一致策略）。覆盖方式：
- HA 实测：手动 unlock 路径 / auto_unlock 路径 / Lovelace 同步 / Developer
  Tools state / 重复触发不卡死
- codex:rescue review：dispatcher signal 多 producer race condition 静态分析

未来若搭建 HACS pytest framework 走单独 change（`add-hacs-pytest-framework`）。

## [0.3.1] - Unreleased

v0.3.0 实测发现的 polish + UX 修复 bundle。daemon 端零代码改动；
HACS 端两个 OpenSpec change 合并到同一个 release（第三个提案 `simplify-path-id`
实施完成后 Codex review 抓到 SSRF 类 high finding 整体回滚，归档为已废弃）：

- `add-camera-gating-on-forward`
- `unlock-as-lock-entity`
- ~~`simplify-path-id`~~（已废弃，详见 archive 中的提案 + design.md 决策对比）

### Added

- **`lock.dooraccess_unlock` entity（"门禁" / "Door access"）**（change
  `unlock-as-lock-entity`）：替代 v0.3.0 两个 unlock button。`_attr_is_locked = True`
  永远（电控锁瞬时开门后立即复位的物理事实）；`async_unlock` fallback chain：
  `entry_data["last_ring_from"]`（响铃 60s 窗口内）> `cfg.stations[0]`。
  失败路径抛 `HomeAssistantError`，HA service 调用方 + HomeKit Lock tile
  看到失败状态——不再静默吞错让 HomeKit 误显示开门成功。失败覆盖三类：
  (1) 无目标（无 last_ring + 无配置默认外机）；(2) `api.unlock()` 抛异常
  （daemon 不可达 / HTTP 错 / 超时）；(3) daemon HTTP 200 + `{"result": <非零>}`
  业务级失败（silent FIN / 外机离线 / ring state machine 拒绝 /
  unsupported / wire 超时 等，review v3 fix）。
  HA → HomeKit Bridge 把 lock domain 自动映射为 **HomeKit Lock Mechanism Service**
  （锁 tile，不是 v0.3.0 button → Outlet 误映射）。`unique_id` 与旧
  `button.dooraccess_unlock` 同名（`<entry_id>_unlock`），但 HA entity_registry
  key 是 `(domain, platform, unique_id)` 不会自动跨 domain 迁移——v0.3.1 **不**
  实现迁移逻辑（保持代码整洁），用户从 v0.3.0 升级时旧 button entry 变 orphan，
  新 lock entity 全新创建，customization 需要重新设置（详见 Migration 段）。

### Removed

- **`button.dooraccess_unlock`**（v0.1.5 室内机开门按钮）：功能并入 `lock.dooraccess_unlock`。
  v0.3.0 该按钮在响铃 60s 窗口外 unavailable，HomeKit Bridge 显示"服务不可用"
  报错。
- **`button.dooraccess_unlock_outdoor`**（v0.1.0 室外机开门按钮）：功能并入
  `lock.dooraccess_unlock`。单外机部署下两个 button 完全等价；多外机暂不在 v0.3.1
  scope（用户已确认；v0.4 候选）。
- 保留 `button.bye` / `button.elev_permit` / `button.elev_up` / `button.elev_down`
  （非 unlock 语义不动）。

### Fixed

- **`camera.dooraccess_outdoor_*` 在 cfg.video.forward=false 时不再创建**
  （change `add-camera-gating-on-forward`）：v0.3.0 仅在 entity `available` 属性
  上 gate forward 状态，导致 entity_registry 注册了灰色卡片；用户点击触发 HA
  frontend `/api/camera_proxy_stream/...?token=undefined` → 403 Forbidden（HA
  stream component 没创建 stream，access_token 没生成，frontend 把字面 `undefined`
  拼到 URL）。修复：把 gate 提前到 `camera.async_setup_entry` 入口，
  forward=false 时直接 return 不注册任何 entity。HomeKit Bridge entity_filter
  含旧 camera entity 时也不会再报"服务不可用"。

### Migration

- 切换 daemon `cfg.video.forward` 状态后**必须** reload HACS 集成（HA UI →
  设置 → 设备与服务 → DoorAccess 卡片 → ⋮ → 重新加载）才能让 camera platform
  重新评估。toggle 是低频操作，不实现 dispatcher signal 自动响应。
- **button.unlock → lock.unlock 自动化迁移（用户手动）**：
  - yaml automation：
    - 旧：`service: button.press / target: { entity_id: button.dooraccess_unlock }`
    - 新：`service: lock.unlock / target: { entity_id: lock.dooraccess_unlock }`
  - HomeKit Bridge entity_filter：把 `button.dooraccess_unlock_outdoor` /
    `button.dooraccess_unlock` 替换成 `lock.dooraccess_unlock`
  - **entity_registry：v0.3.1 不实现自动迁移**（保持代码整洁，单用户场景
    可接受手动重配）。HA registry key 是 `(domain, platform, unique_id)`，
    跨 domain 不会自动迁移：升级后 `button.dooraccess_unlock` /
    `button.dooraccess_unlock_outdoor` 在 HA UI 显示为 orphan（"未提供"），
    `lock.dooraccess_unlock` 全新创建。**用户需手动**：(1) HA UI → 设置 →
    设备与服务 → DoorAccess → 删除 orphan button entries；(2) 在新
    `lock.dooraccess_unlock` 上重新设置 icon / name / area / disabled state /
    HomeKit metadata。如需迁移自动化未来再做（v0.4 候选；当前不做）。
- **行为变化**：v0.3.1 lock entity 永久 available。v0.3.0 旧 `button.dooraccess_unlock`
  在无 ring 时 unavailable 自动跳过 automation——v0.3.1 起任何 `lock.unlock` 服务
  调用都会尝试发 wire（fallback 到 `cfg.stations[0]`）。如需仅响铃窗口内开门，
  yaml automation 显式加 `condition: state / entity_id: binary_sensor.dooraccess_ring
  / state: 'on'`。
- **失败可见性**：`lock.unlock` 服务调用在 (1) 无目标（无 last_ring + 无配置
  默认外机）、(2) daemon wire 报错（异常 / HTTP 错）、(3) daemon HTTP 200 +
  非零 `result`（业务级拒绝，如 `-2` silent FIN / 外机离线、`-8` unsupported、
  `-100` 无配置外机、`-103` 协议错、`-104` wire 超时 等）三类情况下抛
  `HomeAssistantError`，HA service caller 看到失败、HomeKit Lock tile 反馈
  失败状态（v0.3.1 review fix #1 + v3：之前静默吞 Exception **以及** 把 HTTP
  200 + 非零 result 也当作成功，让 HomeKit 误显示"开门成功"）。锁状态本身
  仍始终是 `locked`（电控锁瞬时复位的物理事实）。
  **`switch.dooraccess_auto_unlock` 自动开门路径同样覆盖**（review v4 fix）：
  抽出 `button._check_unlock_response` 共享 helper，`switch._on_ring` 在
  `api.unlock` 返回后执行同一套 result 校验；非零 result 时 ERROR 级别 log
  （fire-and-forget callback 不能 raise，否则 crash dispatcher signal
  handler）+ 跳过 auto_hangup 调度（避免在未真正开门的 session 上挂断）。
  之前 auto_unlock 路径仅 `_LOGGER.info` 记录响应让 HTTP 200 + 非零 result
  无声成功，用户配 auto_unlock + 门没开时无任何 HA 日志可查。

### Documentation

- **`README.md` HomeKit 章节重写**（v0.3.0 写错）：v0.3.0 误导性写"用 HomeKit
  Bridge 一次 include camera + ring + lock"——HA 官方文档明确 Camera / Lock /
  Television / activity-based remote 必须 Accessory 模式，Bridge 协议层无法路由
  camera stream 也不允许 lock。修正为 3 个 HomeKit integration 的拓扑：
  (1) Accessory mode camera + `linked_doorbell_sensor: binary_sensor.dooraccess_ring`
  组成 Doorbell accessory；(2) Accessory mode lock；(3) optional Bridge 收 online /
  switch / 其它 button。同时把 idle 外机不推 RTP 的限制写进 README「限制」段。

## [0.3.0] - 2026-04-27

`add-video-forward` change（与 dooraccess-rs 视频转发能力同步）：暴露每外机一个
`camera.dooraccess_outdoor_<N>` entity，让外机视频流接入 HA + 一键接入 HomeKit
Doorbell。

### Added

- **camera platform**：`PLATFORMS += "camera"`（const.py），新文件 `camera.py`。
  - `DooraccessOutdoorCamera`：每个 cfg.outdoor_stations 一个 entity，
    `unique_id = <entry_id>_outdoor_<idx>_camera`
  - `device_class = doorbell` —— 让 HA `homekit` integration 识别为 HomeKit Doorbell
  - `stream_source()` 返 daemon `/video/<session>/stream.flv` URL；HA stream
    component 用 ffmpeg backend 拉
  - `available` 跟 daemon `/info.video.forward_supported` —— forward off 时
    entity unavailable
- **api.py video methods**：`video_start(outdoor)` / `video_stop(outdoor)` /
  `video_stream_url(session_id)` / `video_snapshot_url(session_id)`
- **`__init__.py` 探活缓存**：`async_setup_entry` 调 `get_info()` 把
  `video.forward_supported` / `video.format` / `outdoor_stations` 列表缓存
  到 `entry_data`（camera platform setup 用）
- **translations**：`entity.camera.outdoor.name` 中文 "外机摄像头 ({idx})" / 英文
  "Outdoor camera ({idx})"，placeholder `{idx}` = 1-based station index
- **README "## 视频转发（v0.3.0）" 章节**：开关说明 / Lovelace card 示例 /
  ring → snapshot 自动化示例 / hAP 资源约束说明
- **README "## 一键接入 HomeKit 门铃" 章节**：5 步 setup + 行为映射表 + HKSV 限制说明

### Changed

- **`binary_sensor.DooraccessRingSensor`**：device_class
  `BinarySensorDeviceClass.OCCUPANCY` → `DOORBELL`（旧 HA core 无 DOORBELL 时
  getattr fallback 到 OCCUPANCY，向后兼容）

### Fixed

- **`__init__.py` setup 阶段连接错误改 `ConfigEntryNotReady`**（Codex review #1）：
  之前 daemon 不可达时 setup 吞掉异常 + 把 `outdoor_stations` 留空，camera
  platform 不创建任何 entity 并永久停留——必须手动 reload 集成才能恢复。
  现在 `aiohttp.ClientError` / `asyncio.TimeoutError` → `ConfigEntryNotReady`
  让 HA 走带退避的自动重试；200 + 损坏 JSON 仍 warn + 降级（重试无意义）
- **camera entity unload 时调 `/video/stop`**（Codex review #2）：之前
  `stream_source()` 起 session 后从不停止，daemon 端 preview 会一直占着
  视频资源等 60s TTL 过期；reload 集成 / 频繁 snapshot 会让新 preview 排队。
  现在 `async_will_remove_from_hass` best-effort 调 `api.video_stop()`
- **manifest.json 加 `stream` 依赖**（Codex review #3）：camera 用
  `CameraEntityFeature.STREAM` 必须依赖 HA 内置 stream 集成才有 ffmpeg backend；
  之前只声明 `["http"]` 在干净 HA 安装上 live view + snapshot fallback 都会
  无声失败
- **`__init__.py` setup 阶段 HTTP 5xx/408/504 也走 `ConfigEntryNotReady`**
  （Codex review v2 #1）：第一轮 fix 只覆盖 transport 错误（aiohttp.ClientError /
  TimeoutError），但 `_get_json` 在 HTTP 4xx/5xx 时抛 `RuntimeError` 仍被 generic
  `except Exception` 吞成 `info={}` → camera 永久空 entity。现新增
  `DooraccessHTTPError(status=...)`（api.py），setup 把 retryable 状态
  (408/425/429/500/502/503/504/509) 转 `ConfigEntryNotReady` 让 HA 自动重试；
  4xx 非 retryable（路径错/鉴权）保持 degrade 行为
- **`camera.stream_source()` 用 daemon 返回的 `stream_url`**（Codex review v2 #2）：
  之前总是 `video_stream_url(sess_id)` 硬编 `.flv` 后缀，无视 `/info.video.format`
  设置；mjpeg 配置下 HA 会拉到错误 URL 永远连不上。现优先用 daemon
  `/video/start` 返回的 canonical `stream_url`（经 `resolve_stream_url` 转
  绝对地址），daemon 不返时按 `entry_data["video_format"]` fallback 重建
  (`stream.flv` / `stream.mjpeg`)。同步删除误导性 `api.video_stream_url()`
  helper（camera.py 是唯一 caller）
- **`api.resolve_stream_url()` 同源校验防 SSRF**（Codex review v3，high）：
  v2 fix 把 daemon 返回的 `stream_url` 直接 trust，绝对 URL 原样穿透。
  受损/被错配的 daemon 可指定任意 host:port 让 HA stream/ffmpeg 抓
  HA admin 接口 / AWS metadata / 第三方服务器（SSRF）。现绝对 URL 必须
  匹配 `(scheme=http, host=<configured daemon host>, port=<configured port>)`
  才返回；不匹配返 `None`，`camera.stream_source()` warn 一行后退回
  按 `video_format` 重建本地 daemon URL 的 fallback 路径。port 比较用
  effective port（显式 `:80` 与隐式 80 一致），hostname 大小写不敏感，
  IPv6 字面量 (`[::1]:8080`) 由 `urllib.parse.urlparse` 正确处理
- **`camera.stream_source()` 改走 HA 端代理 view 防 SSRF-via-redirect**
  （Codex review v4，high）：v3 fix 仅在 string 层校验 daemon 返回的
  `stream_url` 同源；但 HA stream / ffmpeg 默认 follow redirects，受损
  daemon 可对一个看似同源的合法 URL 用 HTTP 302/307/308 redirect 把 fetch
  指向 `http://169.254.169.254/`（AWS metadata）/ HA 内部 admin 接口 /
  任意第三方主机，绕过 same-origin 守护。现 `camera.stream_source()` 返
  HA 本地相对 URL `/api/dooraccess/<path_id>/stream/<session_id>.<ext>`，
  指向新增的 `DooraccessStreamProxyView`（`view.py` 注册在 `async_setup`
  全局）。代理 view 用 `aiohttp` `allow_redirects=False` 拉 daemon 流，
  3xx 返 502 拒绝，2xx pipe bytes，capability 为 URL 里 16-char `path_id`
  （与反向 push view 共用 secret，`hmac.compare_digest` 常量时间比对）。
  daemon 返回的 `stream_url` 字段从此被忽略；`api.resolve_stream_url()`
  保留但标记 DEPRECATED。session_id 形状校验为 UUID 8-4-4-4-12 hex 防注入
- **`camera.stream_source()` 返绝对 URL 修 ffmpeg 解析**（Codex review v5，high）：
  v4 fix 返相对路径 `/api/dooraccess/...` 给 HA stream 组件，但 HA stream/
  ffmpeg pipeline 把 stream_source 作为 ffmpeg input 直接传，**ffmpeg 把
  `/api/...` 当本地文件路径**导致 live view + snapshot fallback 全部失败，
  代理 view 永远拉不到。现用 `homeassistant.helpers.network.get_url(
  allow_internal=True, allow_external=False)` 解析 HA 本地 base URL（如
  `http://127.0.0.1:8123` / `http://homeassistant.local:8123`）后拼接绝对
  URL；解析失败 (`NoURLAvailableError` / 未配 internal_url) error log + 返
  None（camera unavailable，安全的失败模式）。老 HA core 缺
  `helpers.network` 时 fallback 到 `hass.config.internal_url or external_url`
- **`camera.stream_source()` URL 解析失败时不再泄漏 daemon session**
  （Codex review v6 #1，high）：v5 fix 把 URL 解析放在 `video_start()`
  之后——若 `path_id` / `video_format` / `_resolve_ha_local_url()` 任一
  失败，方法直接返 None 而**不调** `/video/stop`，导致 daemon 端 preview
  session 一直占着视频资源等 60s TTL 自然过期，期间所有后续 preview
  会撞 409 / 排队等待。现重排为：先验证 prerequisites（path_id、
  video_format、HA local URL）再调 `video_start`；若 `video_start` 成功
  但返回 malformed body（无 `session_id` 或类型错），best-effort
  `video_stop` 立刻释放
- **`camera._resolve_ha_local_url()` 优先 loopback 修反代/HTTPS-only 配置**
  （Codex review v6 #2，high）：v5 fix 仅用 `get_url(allow_internal=True,
  allow_external=False)`，但反代 + HTTPS-only / 拆分 DNS / hairpin NAT /
  自签证书 / 没配 `internal_url` 的部署里，要么抛 `NoURLAvailableError`，
  要么返一个**本地 ffmpeg 进程根本拉不到的 URL**（公网域名走 hairpin NAT
  失败、自签证书 CN 不匹配等），导致 camera 看似配好但 live view +
  snapshot 静默失败。现先尝试 `http://127.0.0.1:<hass.http.server_port>`
  loopback URL（同主机 ffmpeg 进程必达，绕开反代/DNS/NAT）；HA HTTPS-only
  时先 try `get_url`（可能有合法证书的 internal_url），最后退到
  `https://127.0.0.1:<port>`（可能 ffmpeg 证书校验失败，已知限制）；老
  HA core 没 `hass.http.server_port` 时退回 `get_url` / `internal_url`

### Known limitations

Codex review v7 复审揭示 1 项部署边界，**v0.3.0 暂不修，文档化记账**，v0.4 候选：

- **HA `server_host` 绑定特定非 loopback IP 时 127.0.0.1 不可达**（high；review v7 #1）：
  v6 修复用 `http://127.0.0.1:<hass.http.server_port>` loopback URL 假设 HA
  HTTP server 绑通配（默认 `0.0.0.0`）或 loopback。**实际部署罕见但合法的反例**：
  用户在 `configuration.yaml` 显式 `http: server_host: 192.0.2.11`（仅绑特定
  LAN IP）→ 127.0.0.1 不在 listen 列表 → ffmpeg 拉本地 URL 失败 → camera 看似
  配好但 live view 失败 + daemon session 等 60s TTL 才释放（leak 短窗口）。
  HTTPS-only HA 同样：自签证书 CN ≠ 127.0.0.1 时 ffmpeg 证书校验拒。
  **修复方向（v0.4）**：探测 `hass.http.server_host` 实际绑定地址，loopback
  仅在 wildcard / 含 127.0.0.1 时使用；HTTPS 自签场景显式拒绝并提示用户配
  http-only `internal_url`。
  **影响范围**：家庭默认 HA 部署（wildcard bind + http internal_url）不触发。
  自定义 server_host 用户需在 v0.4 修复前手动配 internal_url 走 http loopback。

### 设计决策记账

- v0.3.0 修复 Codex review v1-v6 共 9 项 high+medium finding（详见 ### Fixed
  各小节）。v7 留下的 1 项是"特殊 HA HTTP 配置下边界"，留给 v0.4。

### Migration

- 默认 `cfg.video.forward=false` 不主动启用——单升级 HACS 不影响现有功能。
- 用户主动开 daemon 端 `cfg.video.forward=true` + restart 后，camera entity
  立刻进 available。
- HomeKit 集成需用户在 HA UI 加一次 "HomeKit Bridge"（HACS 不能代配）。

### 兼容性

- 旧 daemon (v0.2.0) + 新 HACS (v0.3.0)：HACS 探活拿不到 `video.forward_supported`
  字段 → camera entity unavailable，其它功能正常。
- 新 daemon (v0.3.0) + 旧 HACS (v0.2.0)：daemon 视频 endpoint 没消费者，daemon
  自身正常。
- **不强制双端同步**——视频是新增功能不是表面替换（与 v0.1.5/v0.2.0 不同）。

## [0.2.0] - 2026-04-27

`modernize-http-api` change（与 dooraccess-rs REST/JSON API 同期）：跟随 daemon 切换
到 REST/JSON HTTP 表面调整 HACS 端 api.py + view.py。

### Added

- **api.py 加 3 个 JSON method**：`_post_json` / `_put_json` / `_get_json`，替代
  v0.1 的 `_post_form` / `_get` / `_put`
- **`api.get_info()` method**：GET /info 替代 GET /config，HACS 探活 + button 字段映射都用它
- **`api.ack(from, to)` method**：v0.2.0 daemon 暴露 POST /ack endpoint（v0.1 没有）

### Changed

- **api 所有业务 method 改 REST/JSON 路径**：
  - `unlock(from, to)` → POST /unlock JSON body
  - `appoint(from, to, direct)` → POST /elev/up | /elev/down（按 direct 选）
  - `bye(from)` → POST /bye
  - `permit(from, to)` → POST /permit
  - `handshake(api, token)` → PUT /hass（替代 POST / event=doorlink）
- **view.py 反向 push 接收**：`await request.post()` → `await request.json()`；
  daemon v0.2.0 起 push body 是 JSON
- **config_flow.py 探活路径**：GET /config → GET /info（daemon 字段身份校验保持
  v0.1.6 行为：cfg.get("daemon") != "dooraccess-go" → wrong_daemon）
- **button.py 字段映射**：从 cfg["sip"] / cfg["stations"] 改为
  info["monitor"] / info["outdoor_stations"]
- **manifest.json version** 0.1.6 → 0.2.0

### Removed

- `_post_form` method（form-urlencoded 路径完全删除）
- `get_config()` method（被 get_info() 取代）

### Migration

- **双端必须同步升级**到 v0.2.0：v0.1.6 ↔ v0.2.0 协议表面不兼容
  - 旧 HACS + 新 daemon：HACS 走 form POST /，daemon 已删 → 404
  - 新 HACS + 旧 daemon：HACS 走 PUT /hass，旧 daemon 不识别 → 404
- 已配置的集成实例不需要重新填表；HACS 升级后自动用新协议路径

## [0.1.6] - 2026-04-27

`prune-dead-config` change（与 dooraccess-rs 配置精简同期）：跟随 daemon 的
"删 dead config" 调整 HACS 探活逻辑，并加固 daemon 身份校验防 LLT 误发。

### Changed

- **`config_flow.py` 探活身份校验**：从 `cfg.get("brand") != "anjubao"` 改为
  `cfg.get("daemon") != "dooraccess-go"`。
  - daemon v0.1.6 `/config` JSON 不再暴露 yaml 的 `brand` 字段（dead config 删除）
  - daemon v0.1.6 同步加了 `daemon` 字段（守护进程自报身份的固定常量
    `"dooraccess-go"`，不是来自用户配置）—— HACS 严格匹配它做强身份校验
  - 仅查 `sip` 字段是不够的（任何返 200 + `{"sip":"x"}` 的本地 HTTP 服务都能
    通过，然后被 daemon 握手时发出 HA-LLT；这是 Codex review 发现的安全 P1）
- **错误消息 key** `wrong_brand` → `wrong_daemon`（语义更准）+ translations 同步更新

### Migration

- HACS 必须**同步升级**到 v0.1.6：daemon 与 HACS 任一单边升级都会让 config_flow 探活失败
  - 旧 HACS（v0.1.5）+ 新 daemon（v0.1.6）：HACS 找 brand 字段，daemon 没了 → wrong_brand
  - 新 HACS（v0.1.6）+ 旧 daemon（v0.1.5）：HACS 找 daemon 字段，旧 daemon 没暴露 → wrong_daemon
- 已配置的集成实例不受影响（探活只在初始添加 / 重新探活时跑，不影响 push / button）

## [0.1.5] - 2026-04-27

`decouple-automation` change（与 dooraccess-rs 自动化解耦同期）：daemon 退化为 stateless protocol bridge，HACS 接管 ring→unlock 时序与 ring 缓存。

### Added

- **`switch.dooraccess_auto_unlock`**：on 时监听 `dooraccess_ring` event 自动调 `api.unlock()` 触发室内机开门（等价 v0.1 daemon `automation.unlock=0`）。off 时不响应（等价 `=-1`）。**默认 off**（保险），`RestoreEntity` 持久化 HA 重启后保留状态
- **`switch.dooraccess_auto_hangup`**：on 时任意 unlock 成功后延迟 2 秒自动调 `api.bye()`（等价 v0.1 daemon `automation.hangup=2`）。**默认 off**，状态持久化
- **`button.unlock` 的 `available` 属性**：只有 `entry_data["last_ring_from"]` 非空（即 60s ring window 内）时按钮才可点；空时 HA UI 显示 unavailable
- **`switch` platform** 加入 `PLATFORMS` 列表 + 新增 translations `entity.switch.{auto_unlock,auto_hangup}.name`
- **CHANGELOG.md**（本文件）

### Changed

- **`binary_sensor.ring`** 显示名 "门铃" → "**呼叫状态**" / "Ring" → "**Call status**"（语义更准——是"是否在 ring window 内"，不是事件）
- **`binary_sensor.online`** 显示名 "在线" → "**在线状态**" / "Online" → "**Online status**"（与"呼叫状态"命名一致）
- **`view.py`** 收到 `event=ring` 时缓存外机 URI 到 `entry_data["last_ring_from"]`（60s TTL，重复响铃重置 timer 不累加）
- **ring 缓存 + sensor TTL 5s → 60s**（`const.py:RING_AUTO_CLEAR_SECONDS=60`），与 daemon 旧 ring buffer 行为对齐 + 给用户足够时间反应
- **`button.unlock.async_press`** 从 entry_data 读最近响铃外机 URI 作为 `to` 参数发 unlock；**不再发 `to=""`**（daemon v0.1.5 已不支持，会返 -2）
- **manifest.json version** 0.1.0 → 0.1.5

### Migration

- 升级**必须双端同步**到 v0.1.5：旧 HACS（v0.1.0）配新 daemon（v0.1.5）会让"按室内机开门按钮"路径走 to=空 → -2 失败
- 升级后**必须**配 1 个机制才恢复"门铃自动开门"功能：
  - 简单：UI 开 `switch.dooraccess_auto_unlock`
  - 灵活：写 yaml automation `trigger: event dooraccess_ring → action: button.press button.dooraccess_unlock`
- 已有的旧 yaml automation 不需改动（dooraccess_ring event 仍然 fire）

## [0.1.0] - 2026-04-26

首版。HA Custom Component 对接 dooraccess 守护进程 v0.1.0 时代 API。

### Added

- 6 button entity（unlock / unlock_outdoor / bye / elev_permit / elev_up / elev_down）
- 2 binary_sensor entity（ring / online）
- 反向 push view at `/api/dooraccess/<random_path_id>`，带 HA-LLT 鉴权
- config_flow 自动创建 owner LLT 并通过 handshake 注入 daemon（用户 0 token 粘贴）
- `dooraccess_ring/_unlock/_bye/_diagnosis/_reload/_doorlink/_permit/_ack/_appoint` HA event bus
- 中英双语 translations + strings.json
