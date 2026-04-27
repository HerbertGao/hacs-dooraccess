# Changelog

hacs-dooraccess 版本变更记录。

格式：[Keep a Changelog](https://keepachangelog.com)。

## [0.2.0] - 2026-04-27

`modernize-http-api` change（与 dooraccess-go v0.2.0 同步发布）：跟随 daemon 切换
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

`prune-dead-config` change（与 dooraccess-go v0.1.6 同步发布）：跟随 daemon 的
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

`decouple-automation` change（与 dooraccess-go v0.1.5 同步发布）：daemon 退化为 stateless protocol bridge，HACS 接管 ring→unlock 时序与 ring 缓存。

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

首版。HA Custom Component 对接 dooraccess-go v0.1.0 daemon。

### Added

- 6 button entity（unlock / unlock_outdoor / bye / elev_permit / elev_up / elev_down）
- 2 binary_sensor entity（ring / online）
- 反向 push view at `/api/dooraccess/<random_path_id>`，带 HA-LLT 鉴权
- config_flow 自动创建 owner LLT 并通过 handshake 注入 daemon（用户 0 token 粘贴）
- `dooraccess_ring/_unlock/_bye/_diagnosis/_reload/_doorlink/_permit/_ack/_appoint` HA event bus
- 中英双语 translations + strings.json
