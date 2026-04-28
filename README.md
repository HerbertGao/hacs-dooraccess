# DoorAccess (Anjubao) — HACS Custom Component

Home Assistant 前端，对接 [dooraccess-go](../dooraccess-go/) 守护进程（安居宝可视门禁专用）。

不与 [xswxm/doorlink](https://github.com/xswxm/doorlink) 的 HACS 插件兼容——它做了设备级鉴权/绑定，无法指向我们的 IP。本插件**只**配 dooraccess-go。

## 范围

| 功能 | 实体 |
|---|---|
| 1 门禁锁 (v0.3.1) | `lock.dooraccess_unlock`（"门禁"，HomeKit Lock Mechanism；async_unlock 优先用响铃外机，否则 cfg.stations[0]；v0.3.2 momentary 模式：unlock 成功后 state 翻 `unlocked` → 2s → `locked`，匹配电控锁瞬时开门 + 让 HomeKit Lock tile 退出 "正在解锁" transit） |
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

### ⚠️ 持续推流防护（v0.3.2 重要）

外机端**没有协议级 idle 超时**——它不知道有谁在看，daemon 不主动发 req=708 stop 它就持续推 RTP。daemon 的 60s TTL 是「last client disconnect 后倒计时」，但任何
`POST /video/start` 或 `GET stream.flv/snapshot.jpg` 都会刷新 TTL。

如果上游（HA stream / HomeKit / dashboard 缩略图）不停轮询，daemon 永远不会 stop，外机 ISP pipeline 持续工作 → 长期发热、磨损硬件、耗电。

**短期防护**（在 HA 端配置，不需要改 daemon）：

#### 1. Lovelace card 用 snapshot 模式而非 stream

只有用户主动打开摄像头详情页时才拉 stream；首页缩略图用 snapshot：

```yaml
type: picture-glance
camera_image: camera.dooraccess_outdoor_0
camera_view: auto       # ← 不是 live；只在点开时才启动 stream
```

> `camera_view: live` 会让 stream component 持续连 daemon 保活；`auto` 只在 user
> 交互时启动。

#### 2. HomeKit 不启用 HKSV (HomeKit Secure Video)

`configuration.yaml` 里 dooraccess 的 HomeKit accessory 配置：

```yaml
homekit:
  - name: DoorAccess Doorbell
    filter:
      include_entities:
        - camera.dooraccess_outdoor_0
        - binary_sensor.dooraccess_ring
    entity_config:
      camera.dooraccess_outdoor_0:
        # 不要加 support_audio: true / video_codec: copy / linked_motion_sensor:
        # 这些会触发 HKSV-like 持续 stream。仅作普通 IP camera。
```

HKSV 启用后 iOS 端会在锁屏 / 后台持续 fetch 把 daemon 钉住——本场景外机推流非
专业 IP camera，不适合这种用法。

#### 3. 自动化：dashboard 离开 N 秒后主动 stop

如果你想精细化控制可以加自动化（HA → 设置 → 自动化）：

```yaml
automation:
  - alias: "Camera idle auto-stop"
    trigger:
      - platform: state
        entity_id: camera.dooraccess_outdoor_0
        to: 'idle'
        for:
          seconds: 30
    action:
      - service: rest_command.dooraccess_video_stop
        # 需要先在 configuration.yaml 定义 rest_command:
        #   dooraccess_video_stop:
        #     url: "http://<daemon-ip>:8080/video/stop"
        #     method: POST
        #     content_type: "application/json"
        #     payload: '{"outdoor":"06020000@<外机IP>:18022"}'
```

⚠️ 不知道外机 SIP URI 的话从 daemon `GET /info` 的
`outdoor_stations[].sip` 字段抄。

### 中期方案（v0.4 候选）

OpenSpec change `add-rtp-idle-stop`（待提案）：daemon 端加「subscriber-aware
idle stop」——active stream subscriber 数为 0 后真正进入 cooling-down，TTL 不再
被 snapshot/start 刷新；这样 HA 端不需要复杂自动化也能避免持续推流。

## 接入 HomeKit 门铃 / 摄像头 / 门锁

> ⚠️ **v0.3.1 修订**：v0.3.0 README 此处误写 "HomeKit Bridge"。HA 官方文档明确
> [Camera / Lock / Television / activity-based remote 必须用 Accessory 模式](https://www.home-assistant.io/integrations/homekit/)，
> 不能放进 Bridge：HomeKit 协议层 bridge 串行 request/response 无法路由 camera
> stream，lock 也强制要求独立 accessory。

dooraccess 在 HomeKit 里需要**最多 3 个独立的 HomeKit integration**（每个一个 PIN，
每个 iPhone 家庭 app 单独 pair）：

```
┌─────────────────────────────────────────────────────────────────┐
│ #1 Accessory mode — Camera + Doorbell（核心）                   │
│   single entity:        camera.dooraccess_outdoor_0             │
│   linked_doorbell_sensor: binary_sensor.dooraccess_ring         │
│   HomeKit 表现:         门铃 tile（含摄像头预览 + 响铃 push）   │
├─────────────────────────────────────────────────────────────────┤
│ #2 Accessory mode — Lock（必须）                                │
│   single entity:        lock.dooraccess_unlock                  │
│   HomeKit 表现:         门锁 tile（点击开门）                   │
├─────────────────────────────────────────────────────────────────┤
│ #3 Bridge mode — 其它（可选）                                   │
│   include_entities:                                             │
│     binary_sensor.dooraccess_online                             │
│     switch.dooraccess_auto_unlock                               │
│     switch.dooraccess_auto_hangup                               │
│     button.dooraccess_bye / elev_*                              │
└─────────────────────────────────────────────────────────────────┘
```

### 步骤

推荐**全 YAML 配置**（一处 yaml block 配 3 个实例，配置即代码，可 git 跟踪）。
也可以混合（仅 #1 必须 YAML 因为要 `linked_doorbell_sensor`，#2 #3 走 UI 也行）。

#### 全 YAML 方案（推荐）

⚠️ **前置**：如果之前 UI 已经创建过 HomeKit accessory / Bridge，先全部删掉
（设置 → 设备与服务 → 找到 HomeKit 卡片 → ⋮ → 删除），避免端口冲突 + 重复
pair。

编辑 `/config/configuration.yaml`，加：

```yaml
homekit:
  # ──────────── #1 Camera + Doorbell ────────────
  # accessory 模式 + linked_doorbell_sensor → HomeKit 识别为门铃
  # （UI Options flow 不暴露 linked_doorbell_sensor，必须 YAML）
  - name: "DoorAccess Doorbell"
    mode: accessory
    port: 51827
    filter:
      include_entities:
        - camera.dooraccess_outdoor_0
    entity_config:
      camera.dooraccess_outdoor_0:
        linked_doorbell_sensor: binary_sensor.dooraccess_ring
        # 可选 support_audio: false（默认 false；我们没实现双向音频）

  # ──────────── #2 Lock ────────────
  # accessory 模式（HA 文档要求 Lock 必须 accessory，不能 Bridge）
  - name: "DoorAccess Lock"
    mode: accessory
    port: 51828
    filter:
      include_entities:
        - lock.dooraccess_unlock

  # ──────────── #3 Bridge（其它实体）────────────
  # 普通 entity 进 Bridge：online / switch / 非 unlock 的 button
  - name: "DoorAccess Bridge"
    mode: bridge
    port: 51829
    filter:
      include_entities:
        - binary_sensor.dooraccess_online
        - switch.dooraccess_auto_unlock
        - switch.dooraccess_auto_hangup
        - button.dooraccess_bye
        - button.dooraccess_elev_permit
        - button.dooraccess_elev_up
        - button.dooraccess_elev_down
```

**端口规则**：每个 HomeKit 实例占一个 TCP 端口（mDNS 暴露给 iOS）。默认 `21063`，
我们用 51827/828/829（避开默认 + 不互撞）。**必须各不相同**。

**操作流**：

1. 删掉之前 UI 创建的 HomeKit 实例（如有）
2. 把上面 YAML 加到 `/config/configuration.yaml`
3. HA UI → 开发者工具 → YAML 选项卡 → 「检查配置」点击验证语法
4. 通过后点「全部 YAML 配置」下「HomeKit」的「重新加载」（或者 HA 重启；首次
   引入 `homekit:` 块需 restart）
5. 重启后 HA UI → 设置 → 设备与服务 看到 3 个 HomeKit 实例各显示 PIN code
6. iPhone "家庭" app **依次** pair 3 次：
   - "DoorAccess Doorbell" → iOS 识别为**门铃**（自动启用 Doorbell push）
   - "DoorAccess Lock" → iOS 识别为**门锁**
   - "DoorAccess Bridge" → iOS 把里面 entity 各显示为对应类型 tile（开关 +
     binary_sensor + button）
7. 三 tile 推荐都放同一个房间（如"前门"），iOS 会自动把门铃 push 上的"开门"
   快捷键关联到同房间的 lock

> 一次性 setup 之后 HACS 升级 / 删 / 重装都不影响 HomeKit 配对——这 3 个
> integration 是 HA 自身 config_entry，独立持久化。

### HomeKit ↔ dooraccess 行为映射

| HomeKit 端 | HA entity | dooraccess wire |
|---|---|---|
| 门铃响通知（含 snapshot + 开门按钮）| `binary_sensor.dooraccess_ring` `off→on`（DOORBELL device_class）→ 触发 #1 accessory 的 doorbell service | daemon push `event=ring` |
| iOS 家庭 app 看 live | #1 accessory 的 camera service → HA stream component → HACS proxy view → daemon | `/video/<sess>/stream.flv` |
| iOS 锁 tile 点击 | #2 accessory 的 lock service → `lock.dooraccess_unlock.async_unlock` | daemon `POST /unlock` + wire 三帧 |
| 门铃 push 上的"开门"快捷键 | iOS 自动把 #1 doorbell 关联的 Lock 加进 push action（如有 #2 在同房间） | 同上 |

### 限制

- **idle 状态外机不推 RTP**（事件驱动；详见 memory `anjubao_outdoor_rtp_event_triggered.md`）
  → 没人按门铃时点开 #1 camera tile 会显示"无法连接到流"；响铃 60s 内点开能看
  到实时画面。这是协议层限制，不是配置问题。
- **不支持 HKSV (HomeKit Secure Video)**：需要 hAP 端 H.264 → HEVC 真编码 +
  iCloud upload，hAP 资源不够。仅基础 HomeKit Doorbell。
- **Snapshot 路径**走 HA stream component 的 ffmpeg 抓帧（daemon
  `/snapshot.jpg` 永远 503，因 hAP CPU 无法 H.264 → JPEG 解码）；首帧延迟 ~1-2s。
- **不支持 Bridge 模式**（HA 协议层限制；本节写法已是唯一可工作的方式）。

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
