# DoorAccess (Anjubao) — Home Assistant 集成

[HACS](https://hacs.xyz/) 自定义集成，作为 Home Assistant 前端，对接自建安居宝可视门禁守护进程 **[dooraccess-rs](https://github.com/HerbertGao/dooraccess-rs)**（Rust，运行于 OpenWrt 等网关设备）。

不支持 [xswxm/doorlink](https://github.com/xswxm/doorlink) 的设备绑定模型；请与 dooraccess-rs 配套使用。

## 要求

- Home Assistant **2024.1+**（见 `hacs.json`）
- 已安装 HA 内置 **Stream** 集成（`manifest.json` 声明依赖，用于摄像头）
- 网络上可访问的 **[dooraccess-rs](https://github.com/HerbertGao/dooraccess-rs)** 守护进程（默认 HTTP `8080`）
- 守护进程部署与 `config.ini` 说明见 [dooraccess-rs 文档](https://github.com/HerbertGao/dooraccess-rs/blob/main/docs/usage.md)

## 安装

### HACS 自定义仓库（推荐）

1. HACS → **集成** → 右上角 **⋮** → **自定义仓库**
2. 仓库 URL：`https://github.com/HerbertGao/hacs-dooraccess`，类别 **Integration**
3. 安装 **DoorAccess (Anjubao)**，重启 Home Assistant

### 手动安装

将本仓库 `custom_components/dooraccess/` 复制到 `<config>/custom_components/`，重启 HA。

## 配置

### 守护进程（dooraccess-rs）

在网关上的 `config.ini`（生产路径常见为 `/etc/dooraccess/config.ini`，见 dooraccess-rs `package/`）中配置室内机、外机与 Home Assistant 回调。示例（占位地址）：

```ini
sip = 01020304@192.0.2.10:18022
iface = br-door

[listen]
addr = 0.0.0.0
port = 8080

[station "1"]
sip = 01020000@192.0.2.20:18022

[hass]
ipaddr = 192.0.2.30
port = 8123
api = /api/dooraccess/<path_id>
token = <HA 长期访问令牌>

[video]
forward = true
format = flv

[automation]
auto_unlock = false
auto_hangup = false
```

`[hass].api` 为 HA 侧反向推送路径（集成添加后会生成随机 `path_id`）；`token` 为 Long-Lived Access Token。字段语义以 [dooraccess-rs `docs/usage.md`](https://github.com/HerbertGao/dooraccess-rs/blob/main/docs/usage.md) 为准。

### Home Assistant

1. **设置 → 设备与服务 → 添加集成** → 搜索 **DoorAccess**
2. 填写守护进程 **IP**、**HTTP 端口**（默认 `8080`）、可选显示名
3. 集成会 `GET /info` 探活（见下方「兼容性」）、为 owner 用户创建长期访问令牌，并尝试 `PUT /hass` 将 `(api, token)` 写入守护进程
4. 删除集成时会撤销该长期访问令牌

若使用 dooraccess-rs 且 `PUT /hass` 不可用，请将集成生成的推送路径与令牌手动写入 `config.ini` 的 `[hass]` 后重启守护进程；握手失败日志可忽略（见「兼容性」）。

## 架构概览

```
HA 自动化 / UI
      │  HTTP（本地，无客户端鉴权）
      ▼
[hacs-dooraccess] ──► dooraccess-rs :8080  （unlock / video / automation 等）
      ▲
      │  POST /api/dooraccess/<path_id>  Authorization: Bearer <LLT>
      └──────── dooraccess-rs 反向推送（响铃、状态等）
```

## 实体与服务

| 类型 | 实体 ID 模式 | 说明 |
|------|----------------|------|
| `lock` | `lock.dooraccess_unlock` | 开门（响铃窗口内优先最近外机） |
| `button` | `button.dooraccess_bye` 等 | 挂断、电梯相关（依赖守护进程 HTTP 端点） |
| `switch` | `switch.dooraccess_auto_unlock` / `auto_hangup` | 守护进程侧自动开门/挂断开关（遥控器） |
| `binary_sensor` | `binary_sensor.dooraccess_ring` / `online` | 呼叫（约 60s 自动复位）、在线 |
| `camera` | `camera.dooraccess_outdoor_<N>` | 外机视频（需 `video.forward=true` 且 reload 集成） |

### HA 事件

`dooraccess_ring`、`dooraccess_unlock`、`dooraccess_bye` 等（见 `const.py` 中 `EVENT_MAP`），payload 含 `entry_id` 与表单字段。

### 自动化示例

响铃后延迟开门：

```yaml
automation:
  - alias: Ring then unlock
    trigger:
      - platform: event
        event_type: dooraccess_ring
    action:
      - delay: "00:00:02"
      - service: lock.unlock
        target:
          entity_id: lock.dooraccess_unlock
```

也可在 UI 中打开 `switch.dooraccess_auto_unlock` / `auto_hangup`，由守护进程执行策略。

## 视频与 HomeKit（摘要）

- **视频**：守护进程 `video.forward=true` 后，**重新加载**本集成以创建摄像头实体；流经 HA Stream（FLV）。外机无 idle 推流时，非响铃期间可能无法预览（协议限制）。
- **HomeKit**：Camera / Lock 须各自 **Accessory** 模式（非单一 Bridge 打包门铃+锁）。详见 [Home Assistant HomeKit 文档](https://www.home-assistant.io/integrations/homekit/)；配置较长，建议在熟悉 HA YAML 后按需添加 `homekit:` 块。

## 与 dooraccess-rs 的 API 兼容性

本集成沿用原 dooraccess HTTP 契约。配置流要求 `GET /info` 返回 **`daemon`: `dooraccess-rs`**。旧 Go 守护进程曾返回 `dooraccess-go`，**已不再支持**。

| 集成行为 | dooraccess-rs |
|----------|----------------|
| `GET /info` 探活（`daemon` 须为 `dooraccess-rs`） | 支持 |
| `POST /unlock`、`/auto_unlock`、`/auto_hangup`、`GET /automation` | 支持 |
| `POST /video/start`、`/video/stop`、FLV 流 | 支持 |
| `PUT /hass` 握手 | **当前未实现** → 请在 `config.ini` 配置 `[hass]` |
| `POST /bye`、`/elev/up`、`/elev/down`、`/permit`、`/ack` | **当前未实现** → 对应 button 对 rs 无效 |

电梯真实放行与部分历史 Go 版行为一致：项目立场为不实现真实梯控；`permit`/`ack` 在旧栈上亦为非成功语义。

## 故障排查

- HA 日志过滤 `dooraccess`
- 守护进程日志（示例：`logread -e dooraccess-rs`）
- 确认 `GET http://<daemon>:8080/info` 返回 JSON，且 `daemon` 为 `dooraccess-rs`、`brand` 为 `anjubao`
- 反向推送：确认 `[hass].api` / `token` 与 HA 集成一致，且防火墙仅允许 HA 访问 `8080`

## 许可

MIT