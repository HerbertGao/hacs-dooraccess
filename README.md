# DoorAccess (Anjubao) — HACS Custom Component

Home Assistant 前端，对接 [dooraccess-go](../dooraccess-go/) 守护进程（安居宝可视门禁专用）。

不与 [xswxm/doorlink](https://github.com/xswxm/doorlink) 的 HACS 插件兼容——它做了设备级鉴权/绑定，无法指向我们的 IP。本插件**只**配 dooraccess-go。

## 范围

| 功能 | 实体 |
|---|---|
| 1 门禁锁 (v0.3.1) | `lock.dooraccess_unlock`（"门禁"，HomeKit Lock Mechanism；async_unlock 优先用响铃外机，否则 cfg.stations[0]）|
| 4 控制按钮 | `button.bye` / `button.elev_permit` / `button.elev_up` / `button.elev_down`（v0.3.1 起 `button.unlock` 与 `button.unlock_outdoor` 合并到上面的 lock entity） |
| 2 用户偏好开关 | `switch.auto_unlock`（响铃自动开内门）/ `switch.auto_hangup`（开门后自动挂断） |
| 呼叫状态 | `binary_sensor.ring`（60 秒自动复位，HomeKit doorbell device_class）+ HA event `dooraccess_ring` |
| 在线状态 | `binary_sensor.online` |
| 外机摄像头（v0.3.0）| `camera.dooraccess_outdoor_<N>`（每外机一个，HomeKit doorbell device_class，FLV stream 经 HA stream component） |
| HA 事件总线 | `dooraccess_ring` / `_unlock` / `_bye` / `_diagnosis` / `_reload` / `_doorlink` / `_permit` / `_ack` / `_appoint`（带 entry_id + form fields）|

电梯系统真实集成 / `event=permit` 实际放行 — 项目立场不实现，跟 dooraccess-go 一致。

## 安装

### 方式 A：HACS 自定义仓库（推荐）

1. HACS → 集成 → 右上角 ⋮ → 自定义仓库
2. 仓库地址填本仓库的 git URL，类别选 **Integration**
3. 在 HACS 列表里安装 "DoorAccess (Anjubao)"
4. 重启 HA

### 方式 B：手动复制

把 `custom_components/dooraccess/` 整个目录复制到 HA 的 `<config>/custom_components/` 下，重启 HA。

## 配置

**纯本地应用**——HA 这边只填 Host，token 由集成自动创建并通过握手注入守护端，**用户不需要手动同步密钥**。

### dooraccess-go 守护端

`/etc/dooraccess-go/config.yaml` 里 `hass.ipaddr` 填 HA 的 IP；`hass.token` **可留空**（集成握手时会注入到 state.yaml 覆盖）：

```yaml
hass:
  ipaddr: "<HA 主机 IP>"
  port: 8123
  token: ""    # 可选 fallback；HACS 握手会写到 state.yaml
```

如果 hass.token 已经有值，HACS 握手注入的会**覆盖** state.yaml 里的，下次重启 daemon 优先读 state；要"重置"成 config.yaml 的值，删 `/var/lib/dooraccess-go/state.yaml` 即可。

### HA 这边

1. 设置 → 设备与服务 → 添加集成 → 搜索 "DoorAccess"
2. 填表：
   - **Daemon IP**：dooraccess-go 主机的 IP（例 `192.168.2.89`）
   - **Daemon HTTP port**：默认 `8080`
   - **Display name**：随意（默认 "DoorAccess"）
3. 提交。集成会：
   - GET /config 探活 + 校验 brand=anjubao
   - 给当前 owner 用户**自动创建一个长期访问令牌**（10 年有效）
   - POST `event=doorlink&data={"api":"/api/dooraccess/<id>", "token":"<LLT>"}` 给守护端，daemon 写到 state.yaml
   - 之后 daemon 每次反向 push 会用这个 LLT，HA 自己鉴权

集成被删除时会自动 revoke 这个 LLT。

## 工作原理

```
HA UI/automation
   │  按按钮
   ▼
[HACS dooraccess]──POST http://daemon:8080/  event=unlock&from=…&to=…
   │              （纯本地，无认证，跟项目立场 §13.4 一致）
   │
   │              [dooraccess-go daemon]
   │
   ┌──────────────────────────────────┘
   │   反向 push（响铃 / unlock / 启动诊断 / reload）
   │   POST http://ha:8123/api/dooraccess/<random_path_id>
   │   Authorization: Bearer <HA-LLT>   ← 集成握手时塞给 daemon 的
   ▼
[HACS view] requires_auth=True → HA 标准鉴权 → 触发 event bus + 更新 sensor
```

`api_path`（`/api/dooraccess/<random_id>`）在 HA 这边集成创建时随机生成，由 HACS 通过 `event=doorlink` 握手 POST 给守护端，守护端写入 `state.yaml` 持久化，后续重启都用这个 path push。

## 自动化示例

### 方式 A：用 switch（推荐，最少配置）

直接在 HA UI 把 `switch.dooraccess_auto_unlock` 切到 on——响铃时立即开内门。
开 `switch.dooraccess_auto_hangup`——开门后 2 秒自动 bye。
两个 switch 默认 off（保险），状态 HA 重启后保留（RestoreEntity）。

### 方式 B：用 yaml automation（细粒度控制）

响铃后等 2 秒再开内门：

```yaml
automation:
  - alias: "门铃后开内门"
    trigger:
      - platform: event
        event_type: dooraccess_ring
    action:
      - delay: "00:00:02"
      - service: lock.unlock
        target:
          entity_id: lock.dooraccess_unlock
```

v0.3.1 起 `lock.dooraccess_unlock` 是统一开门入口，响铃时段 `async_unlock` 自动用最近响铃外机，
窗口外 fallback 到 `cfg.stations[0]`。无 ring 时也能开主门——故 v0.3.0 那种"无响铃时 unavailable
靠 HA automation 自然跳过"的双保险消失，自动化只要触发就发 wire。如需仅在响铃窗口内开门，
显式加条件 `condition: state / entity_id: binary_sensor.dooraccess_ring / state: 'on'`。

## 视频转发（v0.3.0）

`camera.dooraccess_outdoor_<N>` 实体把外机原生视频流转发到 Home Assistant：

- daemon 主动 dial 外机 `:18022` 发 req=704 start preview，外机推 RTP/H.264 到 daemon UDP 9880
- daemon 把 H.264 NAL 重新封装成 FLV 容器，经 HTTP `/video/<session>/stream.flv` 流给 HA stream component
- HA stream component 用 ffmpeg backend 解码 FLV → 给 Lovelace card / HomeKit / snapshot 用

### 启用

daemon 端 `/etc/dooraccess-go/config.yaml`：

```yaml
video:
  forward: true     # 默认 false，主动开
  format: "flv"     # "flv" 或 "mjpeg"，默认 flv
```

`service dooraccess-go restart` 后**必须 reload HACS 集成**（HA UI → 设置 → 设备与服务
→ DoorAccess 卡片 → ⋮ → 重新加载）才能让 camera platform 重新评估 forward 状态。
之后 `camera.dooraccess_outdoor_*` entity 出现且 available。

关 forward (`forward: false`) → reload 后 entity 不创建，零 RAM/CPU 开销，HA UI 干净
（v0.3.0 旧行为是 entity 创建但 unavailable，会在点击时触发 token=undefined → 403 错误；
v0.3.1 起从 platform setup 入口直接 gate）。

### Lovelace 示例

```yaml
type: picture-glance
title: 门口
camera_image: camera.dooraccess_outdoor_0
camera_view: live
entities:
  - entity: binary_sensor.dooraccess_ring
  - entity: lock.dooraccess_unlock
```

### ring → 自动 snapshot 推送

```yaml
automation:
  - alias: "响铃自动 snapshot 推手机"
    trigger:
      - platform: event
        event_type: dooraccess_ring
    action:
      - service: camera.snapshot
        target:
          entity_id: camera.dooraccess_outdoor_0
        data:
          filename: "/config/www/last_ring.jpg"
      - service: notify.mobile_app_<your_phone>
        data:
          message: "门铃响了"
          data:
            image: "/local/last_ring.jpg"
```

### 资源约束（hAP ac lite）

视频转发 RAM 增量约 5-15 MB。如撞 GOMEMLIMIT=24MiB → 上调到 32MiB（OpenWrt
init.d env）；仍不够 → 关 forward 或换 hAP ax lite (256MB)。详见
`dooraccess-go/CHANGELOG.md` v0.3.0。

## 一键接入 HomeKit 门铃

`camera.dooraccess_outdoor_<N>` (device_class=`doorbell`) +
`binary_sensor.dooraccess_ring` (device_class=`doorbell`) 组合让 HA 内置 HomeKit
integration 自动识别为 HomeKit Doorbell accessory。**只需一次** setup。

### 步骤（5 步）

1. HA UI → 设置 → 设备与服务 → 添加集成 → "HomeKit Bridge"
2. `entity_filter` 字段填：`include_entities` 含 `camera.dooraccess_outdoor_0`（多
   外机就全列）+ `binary_sensor.dooraccess_ring` + `lock.dooraccess_unlock`
3. 创建后 HA 显示 8 位 PIN code
4. iPhone 打开"家庭"app → 添加配件 → 扫码或手输 PIN
5. 配件类别选"门铃" → 完成

之后 HACS 升级 / 删 / 重装都不影响 HomeKit 配置——HomeKit Bridge 是 HA 自身的
config_entry，独立持久化。

### HomeKit ↔ dooraccess 行为映射

| HomeKit 端 | HA entity | dooraccess wire |
|---|---|---|
| 门铃响通知（含画面）| `binary_sensor.dooraccess_ring` (on) → camera live | daemon push `event=ring` + camera 抓帧 |
| iOS 家庭 app 看 live | `camera.dooraccess_outdoor_0` stream | daemon `/video/<sess>/stream.flv` |
| iOS 锁 tile（点击开门）| `lock.dooraccess_unlock` (Lock Mechanism) | daemon `POST /unlock` + wire 三帧 |

### 限制

- 不支持 HKSV (HomeKit Secure Video)：需要 hAP 端 H.264 → HEVC 真编码 + iCloud
  上传，hAP 资源不够。v0.3.0 仅基础 HomeKit Doorbell。
- snapshot 路径走 HA ffmpeg 抓帧（daemon `/snapshot.jpg` 永远 503，因 hAP CPU
  无法 H.264 → JPEG 解码）；首帧延迟 ~1s。

## v0.1 → v0.1.5 升级

**重大变化**：daemon 不再维护 ring buffer 和 unlock timer，自动化时序完全搬到 HA 端。

升级**必须双端同步**（先升 HACS 再升 daemon，或一起升；不要单端升级，会出现 "to=空" 路径不兼容）：

1. **升 HACS**：HACS UI → 集成 → DoorAccess (Anjubao) → 重新下载/更新 → 重启 HA
2. **升 daemon**：scp v0.1.5 binary 到 hAP → restart service
3. **配自动化**（可选但**推荐**）：
   - 简单场景：UI 开 `switch.auto_unlock` / `switch.auto_hangup`
   - 复杂场景：写 yaml automation 用 `dooraccess_ring` 触发

如果之前 daemon `automation.unlock=0` 且不配 HA 自动化，升级后将不再"门铃自动开门"——需要按上面任一方式补配。

旧 `config.yaml` 里的 `automation:` 段可保留（v0.1.5 daemon 会忽略 + log 一行 deprecation warn），也可删除。

## 与 xswxm/doorlink 共存

不要同时启用两个集成——它们都监听 push 但路径不同（`/api/doorlink/...` vs `/api/dooraccess/...`），但 dooraccess-go 一次只能 push 到一个 URL（state.yaml 里只存一个）。如果你之前装了 xswxm/doorlink，先在 HA 里**删除**那个集成再装本集成。

## 已知限制

- 没做 options_flow（改 token / 改 IP 需要删除集成重添）
- 没做 device 重命名（用集成的 Display name 字段）
- ring sensor 60 秒自动复位是写死的（如需改成手动复位，编辑 `const.py:RING_AUTO_CLEAR_SECONDS = 0`）
- `event=permit/ack` 集成里发送但守护端固定返 -8（项目立场，不实现电梯真实放行）

## 调试

- 看集成自身日志：HA → 设置 → 系统 → 日志 → 过滤 `dooraccess`
- 看守护端日志：`ssh root@<daemon-ip> 'logread -e dooraccess-go -f'`
- 验证握手：守护端 `cat /var/lib/dooraccess-go/state.yaml` 应该看到 `hass_api: /api/dooraccess/...` 和 `hass_token: <LLT 值>` 两行
- 验证 push 收到：HA 日志应有 `dooraccess push: ring {...}` 行

## 许可

MIT
