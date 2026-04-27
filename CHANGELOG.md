# Changelog

hacs-dooraccess 版本变更记录。

格式：[Keep a Changelog](https://keepachangelog.com)。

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
