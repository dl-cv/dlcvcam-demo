# dlcvcam API 使用与 HTTP 接口文档

> 适用 CamOS 版本：2026.11.10.0a0
> 样例设备地址：`http://192.168.1.100`；CamOS 默认同时监听 80 与 8000 端口，示例地址不带端口即使用 80，需要非默认端口时写成 `http://<IP>:<端口>`。  
> 文档中所有 JSON 样例均来自真实设备回包。

---

## 1. 概述

`dlcvcam` 是 **CamOS 智能相机 Python API 封装层**。它将原本散落在 Qt Demo 中的 HTTP/WebSocket 调用、GVCP 发现协议、MJPEG 流解析、推理结果解析等逻辑统一封装为类型安全的 Python API，便于：

- 快速开发上位机 Demo、产线测试工具、监控面板；
- 在不同 UI 框架（PyQt / Tkinter / Web / 命令行）间复用同一套业务逻辑；
- 理解 CamOS 后端 HTTP 接口的原始语义。

本包已覆盖的核心能力：

| 能力 | Python API | 底层 HTTP/WebSocket |
|---|---|---|
| 局域网发现相机 | `DiscoveryClient.discover_local()` | GVCP 广播 + `POST /api/gige/discover` |
| 登录鉴权 | `AuthClient.login()` | `POST /api/auth/login` |
| 读取系统状态 | `DlcvCamClient.get_system_status()` | `GET /api/system/status` |
| 读取网络信息 | `DlcvCamClient.get_network_info()` | `GET /api/system/network` |
| 读取相机状态 | `CameraClient.get_status()` | `GET /debug/status` |
| 枚举 V4L2 设备 | `CameraClient.get_devices()` | `GET /debug/devices` |
| 读取用户设置 | `DlcvCamClient.get_user_settings()` | `GET /api/user_settings` |
| 读取监控元信息 | `DlcvCamClient.get_monitor_info()` | `GET /api/system/monitor/info` |
| 单帧拉取 | `PreviewClient.get_frame()` | `GET /preview/frame` |
| MJPEG 流 | `PreviewClient.stream_frames()` | `GET /preview/stream` |
| 手动触发/推理 | `CameraClient.capture()` | `POST /api/capture` |
| 实时状态与结果 | `WsClient.listen_async()` / `listen_sync()` | `WS /ws` |

---

## 2. 认证机制

CamOS 采用 **Cookie + JWT** 双轨鉴权：

1. 客户端调用 `POST /api/auth/login` 提交用户名密码；
2. 服务端在响应头 `Set-Cookie` 中写入两个 HttpOnly Cookie：
   - `access_token`：365 天有效；
   - `refresh_token`：180 天有效；
3. 后续 HTTP 请求由浏览器/HTTP 客户端自动携带 `access_token` Cookie 即可通过鉴权；
4. WebSocket 连接（`/ws`）需要在握手请求的 `Authorization` 头中携带：
   ```text
   Authorization: Bearer <access_token>
   ```

> **注意**：`dlcvcam` 内部使用 `requests.Session` 自动管理 Cookie，因此 HTTP 调用无需手动处理 Token；WebSocket 连接时需要从 `client.access_token` 读取并设置 Header。

---

## 3. dlcvcam Python API 使用

### 3.1 目录结构

```text
dlcvcam-demo/
├── dlcvcam/
│   ├── __init__.py          # 统一入口与模型导出
│   ├── client.py            # DlcvCamClient
│   ├── auth.py              # 登录/登出/Token
│   ├── discovery.py         # 相机发现
│   ├── camera.py            # 相机状态、手动触发
│   ├── preview.py           # 预览配置、单帧、MJPEG 流
│   ├── results.py           # 推理结果解析工具
│   ├── ws.py                # WebSocket 状态与结果订阅
│   └── models.py            # 数据模型
├── docs/
│   └── dlcvcam_api.md       # 本文档
├── demo.py                  # 使用 dlcvcam 封装的 Qt Demo
├── main.py                  # 原始 Qt Demo（保留兼容）
├── main_cli.py              # 命令行 Demo（保存标注图或 --show 开窗）
├── gvcp_discovery.py        # GVCP 发现协议实现
├── gvcp_protocol.py         # GVCP 协议常量
├── preview_utils.py         # 检测框绘制工具
├── requirements.txt         # 演示程序依赖
└── start.bat                # Windows 启动脚本（python main.py）
```

运行入口：

| 入口 | 说明 |
|---|---|
| `python main.py` / `start.bat` | 原始 Qt Demo，保留兼容；Windows 可双击 `start.bat` |
| `python demo.py` | 基于 `dlcvcam` 封装的 Qt Demo，与 `main.py` 功能一致 |
| `python main_cli.py --help` | 命令行版本，可无窗口保存标注图，或加 `--show` 打开窗口 |

### 3.2 快速开始

```python
import asyncio
from dlcvcam import DlcvCamClient

async def main():
    client = DlcvCamClient("http://192.168.1.100")

    # 1. 登录
    client.login("admin", "dlcv2026")

    # 2. 读取系统状态
    sys_status = client.get_system_status()
    print(sys_status.app_version, sys_status.cpu_temp_c)

    # 3. 本地发现相机
    devices = client.discovery.discover_local(timeout=2.0)
    for dev in devices:
        print(dev.display_name, dev.base_url)

    # 4. 读取相机状态
    status = client.camera.get_status()
    print(status.camos.frame_w, status.camos.frame_h, status.camos.fps)

    # 5. 单帧拉取
    frame = client.preview.get_frame()
    with open("/tmp/frame.jpg", "wb") as f:
        f.write(frame.data)

    # 6. 执行一次推理
    result = client.camera.capture()
    print(result.okng, result.elapsed_ms, result.boxes)

asyncio.run(main())
```

### 3.3 主要类说明

#### `DlcvCamClient(base_url, session=None)`

统一入口，组合所有子客户端。

| 属性/方法 | 说明 |
|---|---|
| `auth: AuthClient` | 登录、登出、获取 Token |
| `discovery: DiscoveryClient` | 本地/HTTP 发现相机 |
| `camera: CameraClient` | 相机状态、触发、capture |
| `preview: PreviewClient` | 预览配置、单帧、MJPEG 流 |
| `access_token` | 当前登录 Token |
| `is_logged_in` | 会话中是否存在 access_token |
| `login(user, pwd)` | 快捷登录 |
| `get_system_status()` | 系统状态 |
| `get_network_info()` | 网络信息 |
| `get_user_settings()` | 用户设置（`version` / `updated_at_ms` 位于返回的 `settings` 子树中） |
| `get_monitor_info()` | 监控元信息 |
| `extract_boxes(result)` | 从结果中提取检测框 |
| `extract_okng(result)` | 提取 OK/NG |
| `extract_summary(result)` | 提取可读摘要 |

#### `AuthClient`

| 方法/属性 | 说明 |
|---|---|
| `login(username, password)` | 登录并写入 Cookie，返回 `AuthInfo` |
| `logout()` | 登出并清除 Cookie，成功返回 `True` |
| `me()` | 读取当前登录用户，返回 `AuthInfo` |
| `access_token` | 当前 access_token，供 WebSocket 使用 |

#### `DiscoveryClient`

| 方法 | 说明 |
|---|---|
| `discover_local(timeout, filter_dlcv=True)` | 在本地网卡发送 GVCP 广播，无需登录 |
| `discover_http(timeout)` | 通过已登录后端代理发现 |

#### `CameraClient`

| 方法 | 说明 |
|---|---|
| `get_status()` | `GET /debug/status` |
| `get_devices()` | `GET /debug/devices` |
| `restart()` | `POST /debug/restart` |
| `trigger_once()` | `POST /debug/trigger_once` |
| `capture()` | `POST /api/capture` |
| `save_frame(force=True)` | `POST /api/save_frame` |

#### `PreviewClient`

| 方法 | 说明 |
|---|---|
| `get_config()` | `GET /preview/config` |
| `get_frame()` | `GET /preview/frame` |
| `stream_frames(transport)` | `GET /preview/stream` MJPEG 生成器；`transport` 为兼容字符串字段 |

`get_frame()` 和 `stream_frames()` 返回的 `PreviewFrame.timestamp_ns` 为 `Optional[int]`，单位为纳秒，自 `1970-01-01T00:00:00Z` 起算。时间由设备采集层在收到图像时读取系统时钟，沿预览编码和推理传递；同一 `frame_tag` 的预览时间与 `FlowUpdate.frame_timestamp_ns` 一致。该时间的采样位置在应用接收图像处。

GUI 示例 main.py 和 SDK 示例 demo.py 的右侧信息区显示帧时间、结果帧时间及纳秒原值；日期按运行 Demo 的电脑本地时区显示，并附带时区偏移。

两个 Python 字段类型均为 Optional[int]，新增在数据类末尾，默认值为 `None`；连接旧服务或收到无效时间字段时为 `None`，原有调用方式保持可用。原有 `FlowUpdate.ts_ms` 继续表示结果生成时间。

```python
from datetime import datetime, timezone

frame = client.preview.get_frame()
if frame.timestamp_ns is not None:
    captured_at = datetime.fromtimestamp(frame.timestamp_ns / 1_000_000_000, tz=timezone.utc)
    print(frame.frame_tag, frame.timestamp_ns, captured_at.isoformat())
```

#### `results` 工具函数

| 函数 | 说明 |
|---|---|
| `extract_boxes(result)` | 返回 `[([x1, y1, x2, y2], label), ...]`，坐标为原图整数坐标 |
| `extract_okng(result)` | 返回 `"OK"` / `"NG"` |
| `extract_summary(result)` | 返回中文摘要字符串 |
| `count_results(result)` | 返回目标数量 |

#### `WsClient`

| 方法 | 说明 |
|---|---|
| `listen_async(open_timeout=5.0, recv_timeout=1.0)` | 异步生成器，持续产出 `WsStatusFrame`；接收超时后继续等待 |
| `listen_sync(on_frame, on_error=None, open_timeout=5.0, recv_timeout=1.0, stop_event=None)` | 同步阻塞回调，适合 GUI 后台线程；`stop_event` 需提供 `is_set()` |

---

## 4. HTTP 接口详细参考

以下所有接口均基于样例服务器 `http://192.168.1.100`（默认 80 端口）。CamOS 默认同时监听 80 与 8000 端口，换端口时写成 `http://<IP>:<端口>`。除 `/api/auth/login` 外，其余接口均需先登录（携带 `access_token` Cookie）。

### 4.1 认证接口

#### `POST /api/auth/login`

**功能**：登录并获取 Cookie Token。

**请求头**：

```http
POST /api/auth/login HTTP/1.1
Host: 192.168.1.100
Content-Type: application/json
```

**请求体**：

```json
{
  "username": "admin",
  "password": "dlcv2026"
}
```

**字段说明**：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `username` | string | 是 | 用户名，默认 `admin` |
| `password` | string | 是 | 密码，默认 `dlcv2026` |

**成功响应（200）**：

```json
{
  "success": true,
  "user": {
    "username": "admin",
    "role": "admin"
  },
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "Bearer",
  "expires_in": 31536000
}
```

> 响应体同时返回 access_token，便于无法保存 Cookie 的客户端；常规 HTTP 请求继续依赖 Set-Cookie，WebSocket 握手使用响应头中的 `access_token`。

**响应头（Set-Cookie）**：

```http
Set-Cookie: access_token=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...; HttpOnly; Path=/; Max-Age=31536000
Set-Cookie: refresh_token=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...; HttpOnly; Path=/; Max-Age=15552000
```

| Cookie | 说明 |
|---|---|
| `access_token` | JWT Access Token，365 天有效 |
| `refresh_token` | JWT Refresh Token，180 天有效 |

**失败响应（401）**：

```json
{
  "detail": "用户名或密码错误"
}
```

#### `GET /api/auth/me`

**功能**：读取当前登录用户信息。请求需已登录。

```json
{
  "username": "admin",
  "role": "admin"
}
```

#### `POST /api/auth/logout`

**功能**：清除 `access_token`、`refresh_token` Cookie。

```json
{
  "success": true
}
```

---

### 4.2 系统信息接口

#### `GET /api/system/status`

**功能**：获取设备系统状态、版本、CPU 温度、设备时间。

**请求头**：

```http
GET /api/system/status HTTP/1.1
Host: 192.168.1.100
Cookie: access_token=...
```

**成功响应（200）**：

```json
{
  "system_name": "CamOS",
  "system_version": "12",
  "cpu_temp_c": 61.922,
  "device_time": "2026-11-11T12:47:33.924Z",
  "ts": 1794401253.9242043,
  "app_version": "2026.11.10.0a0",
  "camera_serial": "0000000000000001",
  "startup_status": {
    "status": {
      "app": "ready",
      "camera": "ready",
      "model": "ready",
      "gige_vision": "ready",
      "communication": "ready"
    },
    "errors": {},
    "ready": true,
    "durations_ms": {
      "app": 9080,
      "gige_vision": 86,
      "camera": 1757,
      "communication": 2006,
      "model": 5304
    }
  }
}
```

**字段说明**：

| 字段 | 类型 | 说明 |
|---|---|---|
| `system_name` | string | 固定为 `"CamOS"` |
| `system_version` | string | OS 版本号 |
| `cpu_temp_c` | float / null | CPU 温度（摄氏度） |
| `device_time` | string | 设备当前 UTC 时间，ISO-8601 |
| `ts` | float | 响应生成时的 Unix 时间戳 |
| `app_version` | string | 后端应用版本号 |
| `camera_serial` | string / null | 设备序列号（读取不到时为 null） |
| `startup_status.status` | object | 各启动阶段状态：`app` / `camera` / `model` / `gige_vision` / `communication`，值为 `running` / `ready` / `error` |
| `startup_status.errors` | object | 各阶段错误信息，无错误时为空对象 |
| `startup_status.ready` | bool | 所有阶段是否均已就绪 |
| `startup_status.durations_ms` | object | 各阶段耗时（ms） |

---

#### `GET /api/system/network`

**功能**：获取设备网络配置与网卡状态。

**请求头**：

```http
GET /api/system/network HTTP/1.1
Host: 192.168.1.100
Cookie: access_token=...
```

**成功响应（200）**：

```json
{
  "hostname": "DLCVCAM-0001",
  "device_name": "DLCVCAM-0001",
  "default_iface": "eth0",
  "default_gateway": "192.168.1.1",
  "dns": ["8.8.8.8", "114.114.114.114"],
  "interfaces": [
    {
      "name": "eth0",
      "mac": "02:00:00:00:00:01",
      "operstate": "up",
      "mtu": 1500,
      "speed_mbps": 1000,
      "is_wireless": false,
      "ipv4": ["192.168.1.100/24"],
      "ipv6": ["fe80::92f:b429:3ec:f857/64"]
    },
    {
      "name": "usb0",
      "mac": "02:00:00:00:00:02",
      "operstate": "down",
      "mtu": 1500,
      "speed_mbps": null,
      "is_wireless": false,
      "ipv4": [],
      "ipv6": []
    }
  ],
  "platform": "Linux",
  "ts": 1782188851.621098
}
```

**字段说明**：

| 字段 | 类型 | 说明 |
|---|---|---|
| `hostname` | string | 设备主机名 |
| `device_name` | string | 设备名称（与主机名一致，可在设置页修改） |
| `default_iface` | string / null | 默认路由网卡 |
| `default_gateway` | string / null | 默认网关 IPv4 |
| `dns` | array<string> | DNS 服务器列表 |
| `interfaces` | array<object> | 网卡列表 |
| `interfaces[].name` | string | 网卡名 |
| `interfaces[].mac` | string / null | MAC 地址 |
| `interfaces[].operstate` | string / null | 运行状态，如 `up` / `down` |
| `interfaces[].mtu` | int / null | 最大传输单元 |
| `interfaces[].speed_mbps` | int / null | 网卡速率（Mbps） |
| `interfaces[].is_wireless` | bool | 是否为无线网卡 |
| `interfaces[].ipv4` | array<string> | IPv4 CIDR 列表 |
| `interfaces[].ipv6` | array<string> | IPv6 CIDR 列表 |
| `interfaces[].ssid` | string / null | Wi-Fi SSID（可选） |
| `interfaces[].signal_dbm` | float / null | Wi-Fi 信号强度（可选） |
| `platform` | string | 操作系统平台 |
| `ts` | float | 响应时间戳 |

---

### 4.3 用户设置接口

#### `GET /api/user_settings`

**功能**：读取用户持久化设置，包括相机参数、流程配置、风扇、光源等。

**成功响应片段**：

响应根对象只有 `path` 与 `settings` 两个字段，`version` / `updated_at_ms` 位于 `settings` 内。

```json
{
  "path": "/root/CamOS/.config/UserSetting.json",
  "settings": {
    "camera_settings": {
      "user_sets": {
        "1": {
          "exposure_us": 5276.0,
          "gain_value": 203.0,
          "wb_ratio": { "r": 1800, "g": 1024, "b": 1800 },
          "trigger_mode": "close",
          "roi": null,
          "frame_rate_enable": false,
          "frame_rate": 30.00461849423796,
          "jpeg_quality": 82
        }
      },
      "default_user_set": 1,
      "updated_at_ms": 1793956897020,
      "device": {
        "index": 6,
        "label": "V4L2[6] /dev/video11",
        "device_path": "/dev/video11",
        "control_path": "/dev/video11"
      }
    },
    "version": 1,
    "updated_at_ms": 1794298721360,
    "flow_config": {
      "enabled": true,
      "graph_name": "logo检测-小模型.json",
      "every_n_frames": 1,
      "run_mode": "monitor",
      "trigger_mode": "close",
      "storage": {
        "enabled": true,
        "device_id": "emmc",
        "decision": "all",
        "raw_format": "jpg",
        "jpeg_quality": 92
      }
    },
    "ui": {
      "settings_section": "camera",
      "trigger_mode": "line0",
      "osd_enabled": true,
      "vis_kwargs": {
        "display_bbox": true,
        "display_text": true,
        "display_score": true,
        "font_size": 32,
        "bbox_line_width": 6,
        "bbox_color": "#6dab6e",
        "font_color": "#c8c8c8"
      }
    },
    "fan_settings": {
      "fan_mode": 2,
      "fan_mode_name": "turbo",
      "target_temp_c": 75,
      "zero_temp_c": 65
    },
    "light_source_settings": {
      "enabled": true,
      "slot": "OUTPUT1",
      "active_level": "high"
    },
    "kernel_light_source_settings": {
      "enabled": false,
      "gpio_slot": "OUTPUT1",
      "active_level": "low"
    },
    "communication_settings": {
      "enabled_protocols": ["gpio_output"]
    }
  }
}
```

写入使用 `PATCH /api/user_settings`，请求体可携带 `ui` / `flow_config` / `camera_settings` / `fan_settings` 子树；`dlcvcam` 只封装了读取。

**关键字段说明**：

| 字段 | 说明 |
|---|---|
| `settings.camera_settings.user_sets` | 用户参数集，键为集号（1/2/3），含曝光、增益、白平衡、触发方式、ROI、JPEG 质量 |
| `settings.camera_settings.default_user_set` | 开机默认加载的用户集 |
| `settings.camera_settings.device` | 当前使用的 V4L2 设备 |
| `settings.flow_config.enabled` | 流程是否启用 |
| `settings.flow_config.graph_name` | 流程文件名 |
| `settings.flow_config.run_mode` | 运行模式：`monitor` / `capture` / `manual` / `trigger` |
| `settings.flow_config.storage.*` | 存图配置 |
| `settings.ui.*` | 界面配置，如 OSD、可视化绘制参数、触发方式 |
| `settings.fan_settings.*` | 风扇模式、目标温度、温度曲线等 |
| `settings.light_source_settings.*` / `settings.kernel_light_source_settings.*` | 光源与内核光源配置 |
| `settings.communication_settings.*` | 通信协议开关 |
| `settings.version` / `settings.updated_at_ms` | 设置版本与最近更新时间（位于 `settings` 内） |

---

### 4.4 相机发现接口

#### `POST /api/gige/discover`

**功能**：由后端在本地所有网卡广播 GVCP DISCOVERY，返回局域网内 GigE Vision 相机列表。

**请求头**：

```http
POST /api/gige/discover HTTP/1.1
Host: 192.168.1.100
Content-Type: application/json
Cookie: access_token=...
```

**请求体**：

```json
{
  "timeout": 2.0
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `timeout` | float | 否 | 等待响应时间，默认 2.0 秒 |

**成功响应（200）**：

```json
[
  {
    "ip": "192.168.1.100",
    "mac": "02:00:00:00:00:01",
    "subnet_mask": "255.255.255.0",
    "gateway": "192.168.1.1",
    "vendor": "DLCV",
    "model": "DLCV-CAM-RS016C-4G128",
    "version": "1.0.0",
    "serial": "0000000000000001",
    "user_name": "DLCVCAM-0001",
    "manufacturer_info": "DLCVCAM-0001",
    "cur_ip_set": 5,
    "sup_ip_set": 7,
    "discovered_on_iface": "eth0"
  }
]
```

**字段说明**：

| 字段 | 类型 | 说明 |
|---|---|---|
| `ip` | string | 相机 IP 地址 |
| `mac` | string | 相机 MAC 地址 |
| `subnet_mask` | string | 子网掩码 |
| `gateway` | string | 网关 |
| `vendor` | string | 厂商名 |
| `model` | string | 型号 |
| `version` | string | 固件版本 |
| `serial` | string | 序列号 |
| `user_name` | string | 用户自定义名称 |
| `manufacturer_info` | string | 制造商信息 |
| `cur_ip_set` | int | 当前 IP 配置模式 |
| `sup_ip_set` | int | 支持的 IP 配置模式 |
| `discovered_on_iface` | string | 发现时使用的本地网卡 |

> `discovered_on_iface` 为收到 DISCOVERY_ACK 的本地网卡名；Windows 上可能是“以太网”等中文名称。

---

### 4.5 相机状态接口

#### `GET /debug/status`

**功能**：获取相机运行状态、帧率、曝光、触发模式、能力集，以及预览可用性、GPIO 输出、结果指示灯和用户参数集状态。

**请求头**：

```http
GET /debug/status HTTP/1.1
Host: 192.168.1.100
Cookie: access_token=...
```

**成功响应（200）**：

```json
{
  "started_camera": true,
  "startup_error": null,
  "device_labels": ["V4L2[0] /dev/video-camera0", "V4L2[1] /dev/video-dec0", "..."],
  "last_frame_at": 1794401092.126383,
  "camos": {
    "online": true,
    "is_open": true,
    "is_grabbing": true,
    "fps": 29.98169002165441,
    "frame_seq": 3099019,
    "frame_tag": 3099019,
    "frame_w": 1456,
    "frame_h": 1088,
    "native_frame_seq": 3099019,
    "preview_fps": 29.965164627379632,
    "preview_fragment_fps": 29.965157491425114,
    "preview_bps": 2460749.7204202437,
    "preview_seq": 3099018,
    "preview_tag": 3099018,
    "preview_protocol": "compressed_image",
    "preview_transport": "mjpeg",
    "preview_mime_type": "image/jpeg",
    "preview_backend": "rga+mpp-jpeg",
    "preview_encode_ms": 6.608270981814712,
    "encoder_backend": "rga+mpp-jpeg",
    "encoder_latency_ms": 6.608270981814712,
    "encoded_bps": 2460749.7204202437,
    "preview_error": null,
    "preview_available": true,
    "preview_encoder_state": "running",
    "preview_error_code": null,
    "preview_failed_seq": null,
    "preview_retry_at_ms": null,
    "jpeg_quality": 82,
    "exposure_us": 5276.0,
    "gain": 203.0,
    "gain_value": 203.0,
    "wb_k": 5600.0,
    "wb_ratio": { "r": 1800, "g": 1024, "b": 1800 },
    "roi": null,
    "trigger_mode": "close",
    "trigger_status": {
      "mode": "close",
      "supported_modes": ["close", "software", "comm", "line0"],
      "last_trigger_ok": false,
      "last_trigger_error": null,
      "last_trigger_at": 0.0,
      "raw": {
        "mode": "close",
        "mode_label": "free_run",
        "requested_mode": "close",
        "supported_modes": ["close", "software", "comm", "line0"],
        "line0_supported": true,
        "close_loop_enabled": true,
        "close_loop_backend_ready": true,
        "close_loop_running": false,
        "close_loop_hz": 10.0,
        "close_loop_count": 0,
        "driver_run_mode_requested": "free_run",
        "driver_run_mode_last_ok": true,
        "external_trigger_gate_supported": true,
        "external_trigger_gate_enabled": false
      }
    },
    "capabilities": {
      "exposure": {
        "available": true,
        "active": true,
        "unit": "us",
        "name": "exposure",
        "minimum": 29,
        "maximum": 33289,
        "step": 1,
        "default": 16370,
        "value": 5276,
        "flags": [],
        "min": 29,
        "max": 33289
      },
      "analogue_gain": {
        "available": true,
        "active": true,
        "unit": "raw",
        "name": "analogue_gain",
        "minimum": 0,
        "maximum": 240,
        "step": 1,
        "default": 0,
        "value": 203,
        "flags": []
      },
      "vblank": {
        "available": true,
        "active": true,
        "unit": "lines",
        "name": "vertical_blanking",
        "minimum": 1162,
        "maximum": 1047487,
        "step": 1,
        "default": 1162,
        "value": 1162,
        "flags": []
      }
    },
    "last_error": null,
    "result_led_supported": true,
    "result_led_enable": true,
    "gpio_outputs": {
      "OUTPUT1": {
        "slot": "OUTPUT1",
        "configured": true,
        "enabled": true,
        "reserved": false,
        "chip": "gpio0",
        "offset": 23,
        "consumer": "smartcam-gpio-output1",
        "steady_mode": "idle",
        "idle_level": 0,
        "busy": false,
        "busy_reason": null,
        "last_error": null
      }
    },
    "current_user_set": 1,
    "default_user_set": 1,
    "dirty": false,
    "user_sets_saved": [1]
  }
}
```

**字段说明**：

| 字段 | 类型 | 说明 |
|---|---|---|
| `started_camera` | bool | 相机是否已启动 |
| `startup_error` | string / null | 启动错误信息 |
| `device_labels` | array<string> | 本机 V4L2 设备列表 |
| `last_frame_at` | float | 最近一次收到帧的时间戳 |
| `camos.online` | bool | 相机是否在线 |
| `camos.is_open` | bool | 相机是否已打开 |
| `camos.is_grabbing` | bool | 是否正在抓流 |
| `camos.fps` | float | sensor 帧率 |
| `camos.frame_seq` | int | 当前帧序号 |
| `camos.frame_tag` | int | 当前帧标签（用于与结果对齐） |
| `camos.frame_w` | int | 图像宽度 |
| `camos.frame_h` | int | 图像高度 |
| `camos.preview_fps` | float | 预览流帧率 |
| `camos.preview_bps` | float | 预览流码率（bits/s） |
| `camos.preview_protocol` | string | 预览协议，现行为 `compressed_image` |
| `camos.preview_transport` | string | 兼容字段；现行值为 `mjpeg` |
| `camos.preview_mime_type` | string | MIME 类型 |
| `camos.preview_backend` | string | 编码后端，如 `rga+mpp-jpeg` |
| `camos.preview_encode_ms` | float | 编码耗时 |
| `camos.preview_available` | bool | 预览当前是否可用 |
| `camos.preview_encoder_state` | string | 编码器状态，如 `running` / `retry_wait` |
| `camos.preview_error_code` | string / null | 预览错误码 |
| `camos.preview_failed_seq` / `preview_retry_at_ms` | int / null | 失败帧序号与下次重试时间 |
| `camos.jpeg_quality` | int | JPEG 质量 |
| `camos.exposure_us` | float | 曝光时间（微秒） |
| `camos.gain` / `gain_value` | float | 模拟增益 |
| `camos.wb_k` | float | 白平衡色温（K） |
| `camos.wb_ratio` | object | 白平衡比值 `{r, g, b}` |
| `camos.roi` | array<int> / null | ROI `[x, y, w, h]` |
| `camos.trigger_mode` | string | 当前触发模式 |
| `camos.trigger_status` | object | 触发状态详情，`raw` 含闭源/外触发/运行模式的原始状态 |
| `camos.capabilities` | object | 各能力参数范围 |
| `camos.last_error` | string / null | 相机最近一次错误 |
| `camos.result_led_supported` / `result_led_enable` | bool | 结果指示灯是否支持/开启 |
| `camos.gpio_outputs` | object | GPIO 输出通道状态，键为 `OUTPUT1` / `OUTPUT2` |
| `camos.current_user_set` / `default_user_set` | int | 当前/默认用户参数集 |
| `camos.dirty` | bool | 相机参数是否有未保存修改 |
| `camos.user_sets_saved` | array<int> | 已保存的用户参数集列表 |

**`capabilities` 子字段说明**：

| 字段 | 说明 |
|---|---|
| `available` | 该能力是否可用 |
| `active` | 该能力是否激活 |
| `unit` | 单位，如 `us`、`raw`、`lines` |
| `minimum` / `maximum` | 最小/最大值（后端同时返回 `min` / `max` 兼容旧客户端） |
| `step` | 步进 |
| `default` | 默认值 |
| `value` | 当前值 |

---

#### `GET /debug/devices`

**功能**：枚举本机所有 V4L2 视频设备。

**成功响应（200）**：

```json
{
  "devices": [
    {
      "index": 0,
      "label": "V4L2[0] /dev/video-camera0",
      "device_path": "/dev/video-camera0",
      "control_path": "/dev/video-camera0"
    }
  ]
}
```

| 字段 | 说明 |
|---|---|
| `index` | 设备索引 |
| `label` | 设备标签 |
| `device_path` | 视频节点路径 |
| `control_path` | 控制节点路径 |

---

### 4.6 预览接口

#### `GET /preview/config`

**功能**：查询当前预览协议、传输方式、后端等元信息。

**成功响应（200）**：

```json
{
  "protocol": "compressed_image",
  "transport": "mjpeg",
  "mime_type": "image/jpeg",
  "backend": "rga+mpp-jpeg",
  "stream_url": "/preview/stream",
  "frame_url": "/preview/frame",
  "last_error": null,
  "preview_available": true,
  "preview_encoder_state": "running",
  "preview_error_code": null,
  "preview_error": null,
  "preview_failed_seq": null,
  "preview_retry_at_ms": null
}
```

| 字段 | 说明 |
|---|---|
| `protocol` | 预览协议，现行为 `compressed_image` |
| `transport` | 兼容字符串字段；现行统一返回 `mjpeg` |
| `mime_type` | 数据 MIME 类型 |
| `backend` | 编码后端，如 `rga+mpp-jpeg` |
| `stream_url` | 流地址 |
| `frame_url` | 单帧地址 |
| `last_error` | 最近一次预览错误 |
| `preview_available` | 预览当前是否可用 |
| `preview_encoder_state` | 编码器状态，如 `running` / `retry_wait` |
| `preview_error_code` / `preview_error` | 预览错误码与错误信息 |
| `preview_failed_seq` / `preview_retry_at_ms` | 失败帧序号与下次重试时间 |

---

#### `GET /preview/frame`

**功能**：拉取最新一帧 JPEG。

**响应头**：

```http
HTTP/1.1 200 OK
X-Frame-Tag: 3099023
X-Frame-Timestamp-Ns: 1794401256123456789
Content-Length: 82074
Content-Type: image/jpeg
```

**响应体**：JPEG 二进制数据。

| 头字段 | 说明 |
|---|---|
| `X-Frame-Tag` | 该帧的 frame_tag，用于与推理结果匹配 |
| `X-Frame-Timestamp-Ns` | 成功返回 JPEG 时必有的响应头，十进制 Unix 纳秒时间戳，表示设备收到该图像的时间 |
| `Content-Type` | 固定 `image/jpeg` |
| `Content-Length` | JPEG 字节数 |

---

#### `GET /preview/stream`

**功能**：实时 MJPEG multipart 流。历史 `transport` 查询参数仍可传字符串，但后端忽略其值并统一返回 MJPEG。

**请求示例**：

```http
GET /preview/stream HTTP/1.1
Host: 192.168.1.100
Cookie: access_token=...
```

**响应头**：

```http
HTTP/1.1 200 OK
Content-Type: multipart/x-mixed-replace; boundary=frame
```

**响应体片段**：

```text
--frame
Content-Type: image/jpeg
Content-Length: 82074
X-Frame-Tag: 3099025
X-Frame-Timestamp-Ns: 1794401256203456789

<JPEG 字节>
--frame
...
```

| 头字段 | 说明 |
|---|---|
| `boundary` | 固定为 `frame` |
| `Content-Type` | `image/jpeg` |
| `Content-Length` | 当前帧 JPEG 字节数 |
| `X-Frame-Tag` | 当前帧 tag |
| `X-Frame-Timestamp-Ns` | 每个 JPEG 分段必有的头，含义同单帧接口 |

---

### 4.7 推理与触发接口

#### `POST /api/capture`

**功能**：手动触发一次“取图 → 推理 → 存图”周期。拍照与流程解耦：无论流程是否启用、`run_mode` 和存储决策如何，都会强制保存当前帧；流程启用时一并执行推理。可选查询参数 `run_flow=true` 用于强制尝试运行流程。

**请求头**：

```http
POST /api/capture HTTP/1.1
Host: 192.168.1.100
Cookie: access_token=...
```

**成功响应（200）**：

```json
{
  "ok": true,
  "okng": "NG",
  "inference_ok": true,
  "inference_error": null,
  "elapsed_ms": 233.48622100002103,
  "inference_elapsed_ms": 32.928651984548196,
  "json_results": {
    "last": {
      "by_image": [
        {
          "origin_index": 0,
          "original_size": [1456, 1088],
          "results": [
            {
              "category_id": 0,
              "category_name": "logo",
              "score": 0.9995818734169006,
              "area": 15941.3515625,
              "with_mean": false,
              "foreground_mean": 0.0,
              "background_mean": 0.0,
              "bbox": [429.939453125, 372.8544921875, 722.490234375, 439.9580078125],
              "metadata": {
                "global_bbox": [429.939453125, 372.8544921875, 722.490234375, 439.9580078125],
                "is_rotated": false
              },
              "poly": [[[435.939453125, 376.8544921875], "..."]]
            }
          ],
          "ok": false,
          "reason": "检测到 1 处缺陷目标",
          "result_summary": "检测到1个logo\nlogo，[429, 372, 722, 439]，面积：19631"
        }
      ],
      "okng": "NG"
    },
    "by_node": {
      "3": {
        "by_image": ["...（结构同 last.by_image）"],
        "okng": "NG"
      }
    }
  },
  "json_by_node": { "3": { "...": "..." } },
  "preview_images": [],
  "preview_by_node": {},
  "text_by_node": {},
  "summary": {
    "1": { "num_images": 1, "num_results": 0 },
    "2": { "num_images": 1, "num_results": 1 },
    "3": { "num_images": 0, "num_results": 1 }
  },
  "storage": {
    "enabled": true,
    "attempted": true,
    "saved": true,
    "frame_seq": 3099024,
    "frame_tag": 3099024
  },
  "run_index": 853
}
```

**字段说明**：

| 字段 | 类型 | 说明 |
|---|---|---|
| `ok` | bool | 本次周期是否成功完成（不表示 OK/NG 判定） |
| `okng` | string | 整体判定结果：`OK` / `NG` |
| `inference_ok` | bool | 推理是否成功执行 |
| `inference_error` | string / null | 推理错误信息 |
| `elapsed_ms` | float | 整个周期耗时（ms） |
| `inference_elapsed_ms` | float | 推理耗时（ms） |
| `json_results` | object | 推理结果聚合 |
| `json_results.last` | object | 最终流程输出结果 |
| `json_results.by_node` | object | 按节点 ID 聚合的结果 |
| `json_by_node` | object | 与 `by_node` 一致，兼容字段 |
| `preview_images` | array | 节点预览图（通常为空） |
| `preview_by_node` | object | 按节点预览图 |
| `text_by_node` | object | 按节点文本输出 |
| `summary` | object | 各节点图像数/结果数统计 |
| `storage` | object | 存图状态 |
| `run_index` | int | 运行序号 |

**`json_results.last.by_image[i]` 字段说明**：

| 字段 | 说明 |
|---|---|
| `origin_index` | 输入图像索引 |
| `original_size` | 原始图像尺寸 `[w, h]` |
| `results` | 检测目标数组 |
| `results[].category_id` | 类别 ID |
| `results[].category_name` | 类别名 |
| `results[].score` | 置信度 |
| `results[].bbox` | 检测框 `[x1, y1, x2, y2]` |
| `results[].area` | 实例面积（分割结果，检测任务可能没有） |
| `results[].with_mean` / `foreground_mean` / `background_mean` | 按目标区域统计的灰度信息（分割/分类节点输出） |
| `results[].poly` | 实例轮廓点集（分割结果，检测任务可能没有） |
| `results[].metadata.global_bbox` | 全局坐标框 |
| `results[].metadata.is_rotated` | 是否为旋转框 |
| `ok` | 该图是否判定为 OK |
| `reason` | 判定原因 |
| `result_summary` | 中文摘要（WebSocket 中常见） |

**`storage` 字段说明**：

| 字段 | 说明 |
|---|---|
| `enabled` | 存图功能是否启用 |
| `attempted` | 是否尝试存图 |
| `saved` | 是否实际保存成功 |
| `frame_seq` / `frame_tag` | 本次周期的帧序号/帧标签 |
| `path` / `vis_paths` 等 | 实际保存成功时的文件路径，字段随存储类型不同 |

---

#### `POST /api/save_frame`

**功能**：保存当前帧，不执行流程。

**请求体**：

```json
{
  "force": true
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `force` | bool | 否 | `true` 时绕过 OK/NG 决策强制保存 |

**响应**：与 `/api/capture` 结构一致，但推理结果通常为空。

---

#### `POST /debug/trigger_once`

**功能**：软触发一次拍照（仅 trigger 模式有意义）。

**成功响应**：

```json
{
  "ok": true,
  "trigger_status": {
    "mode": "software",
    "supported_modes": ["close", "software", "comm", "line0"],
    "last_trigger_ok": true,
    "last_trigger_error": null,
    "last_trigger_at": 1794401301.5
  }
}
```

---

### 4.8 WebSocket 接口

#### `WS /ws`

**功能**：每 100ms 推送一次状态 JSON，包含相机状态、启动状态和可选的推理结果 `flow_update`。现行版本不再通过 `/ws` 推送画面数据，实时画面统一走 `GET /preview/stream`（旧版本曾推送 `preview_frame` base64 图，客户端字段保留兼容）。

**握手请求头**：

```http
GET /ws HTTP/1.1
Host: 192.168.1.100
Authorization: Bearer <access_token>
```

**单条消息结构**：

```json
{
  "camos": { "/* 同 /debug/status 中的 camos */": "..." },
  "stream_fps": 0.0,
  "stream_bps": 0.0,
  "ai_data": [],
  "startup_status": {
    "status": { "app": "ready", "camera": "ready", "model": "ready", "gige_vision": "ready", "communication": "ready" },
    "errors": {},
    "ready": true,
    "durations_ms": { "app": 9080, "camera": 1757, "model": 5304 }
  },
  "flow_update": {
    "id": 3051268,
    "ok": true,
    "frame_seq": 3099024,
    "frame_tag": 3099024,
    "frame_timestamp_ns": "1794401256163456789",
    "graph_name": "logo检测-小模型.json",
    "elapsed_ms": 32.928651984548196,
    "inference_ok": true,
    "json_results": { "/* 同 /api/capture 的 json_results */": "..." },
    "storage": {
      "enabled": false,
      "attempted": false,
      "saved": false,
      "frame_seq": 3099024,
      "frame_tag": 3099024
    },
    "error": null,
    "ts_ms": 1794401256507,
    "infer_fps": 25.0
  }
}
```

**字段说明**：

| 字段 | 说明 |
|---|---|
| `camos` | 与 `/debug/status` 结构一致的完整快照 |
| `stream_fps` / `stream_bps` | 压缩预览流帧率与码率；没有 `/preview/stream` 订阅时可能为 0 |
| `ai_data` | 预留字段 |
| `startup_status` | 各启动阶段状态，结构同 `/api/system/status` 的 `startup_status` |
| `flow_update` | 有新的推理、存图或失败结果时存在，推理和存图字段参见 `/api/capture` 的顶层结果一致 |
| `flow_update.id` | 结果唯一 ID |
| `flow_update.frame_tag` | 结果对应的帧 tag，需与画面 tag 匹配 |
| `flow_update.frame_timestamp_ns` | 有结果时必有，十进制字符串，Unix 纳秒时间戳；对应输入帧的采集时间。使用字符串保留 JavaScript 中的整数精度 |
| `flow_update.ts_ms` | 结果生成时间，Unix 毫秒时间戳 |
| `flow_update.infer_fps` | 推理帧率；同一结果超过 1.5 秒后会衰减为 null 再推一次 |
| `flow_update.storage` | 存图状态，含 `frame_seq` / `frame_tag` |
| `preview_frame` / `preview_frame_tag` | 旧版本字段，现行 `/ws` 不再推送画面；预览图请用 `/preview/stream` 或 `/preview/frame` |

> **匹配规则**：图像每帧携带 `frame_tag`（来自 MJPEG 的 `X-Frame-Tag`），推理结果携带同一 `frame_tag`。客户端应优先使用精确匹配的结果；无精确匹配时，使用最新收到的结果保证画面始终有 overlay。

#### `dlcvcam.WsClient` 封装用法

```python
import asyncio
from dlcvcam import DlcvCamClient, WsClient

client = DlcvCamClient("http://192.168.1.100")
client.login("admin", "dlcv2026")

ws_client = WsClient(client.base_url, client.access_token)

async def main():
    async for frame in ws_client.listen_async():
        if frame.flow_update:
            print("result", frame.flow_update.okng, "tag", frame.flow_update.frame_tag)

asyncio.run(main())
```

GUI 后台线程可使用同步回调：

```python
ws_client.listen_sync(
    on_frame=lambda frame: print(frame.camos.fps if frame.camos else None),
    on_error=lambda exc: print(exc),
    stop_event=some_event_with_is_set(),
)
```

> 现行版本 `/ws` 不再推送画面，`WsStatusFrame.preview_frame` 通常为 `None`；画面请用 `PreviewClient.stream_frames()` 或 `get_frame()`。

---

## 5. 错误处理

### 5.1 HTTP 状态码

| 状态码 | 含义 | 典型场景 |
|---|---|---|
| 200 | 成功 | 正常返回 JSON / 图像 |
| 401 | 未认证 | 未登录或 Token 过期 |
| 403 | 无权限 | 操作员尝试访问 admin-only 接口 |
| 404 | 不存在 | 接口路径错误 |
| 422 | 参数校验失败 | 请求体字段类型/范围错误 |
| 500 | 服务端内部错误 | 相机未就绪、流程执行失败 |
| 503 | 服务不可用 | GigE Vision 服务未运行 |

### 5.2 未认证响应

```json
{
  "detail": "Not authenticated"
}
```

### 5.3 Python 异常

`dlcvcam` 方法在 HTTP 失败时抛出 `requests.exceptions.HTTPError` 或 `requests.exceptions.RequestException`，调用方应自行捕获：

```python
from requests.exceptions import HTTPError, RequestException

try:
    client.login("admin", "dlcv2026")
except HTTPError as e:
    print("登录失败:", e.response.json().get("detail"))
except RequestException as e:
    print("网络错误:", e)
```

---

## 6. 完整示例：命令行抓取一帧并打印结果

```python
# save_frame_demo.py
import sys
from dlcvcam import DlcvCamClient

def main():
    url = sys.argv[1] if len(sys.argv) > 1 else "http://192.168.1.100"
    client = DlcvCamClient(url)

    # 1. 登录
    client.login("admin", "dlcv2026")
    print("登录成功，用户:", client.auth.me().username)

    # 2. 系统状态
    sys_status = client.get_system_status()
    print(f"CamOS {sys_status.app_version}, CPU {sys_status.cpu_temp_c}°C")

    # 3. 发现相机
    devices = client.discovery.discover_local(timeout=2.0)
    print(f"发现 {len(devices)} 台相机")
    for dev in devices:
        print(" -", dev.display_name)

    # 4. 相机状态
    status = client.camera.get_status()
    if status.camos:
        print(f"相机: {status.camos.frame_w}x{status.camos.frame_h} @ {status.camos.fps:.2f}fps")

    # 5. 抓取单帧
    frame = client.preview.get_frame()
    path = "/tmp/camos_frame.jpg"
    with open(path, "wb") as f:
        f.write(frame.data)
    print(f"已保存单帧: {path}, tag={frame.frame_tag}, size={len(frame.data)} bytes")

    # 6. 执行推理
    result = client.camera.capture()
    print(f"推理结果: {result.okng}, 耗时 {result.elapsed_ms:.2f} ms, 目标数 {len(result.boxes)}")
    for obj in result.boxes:
        x1, y1, x2, y2 = obj.bbox
        print(f"  [{obj.category_name}] score={obj.score:.4f} bbox=({x1:.1f}, {y1:.1f}, {x2:.1f}, {y2:.1f})")

if __name__ == "__main__":
    main()
```

---

## 7. 附录：原始 HTTP 请求/响应对照

### 7.1 登录并保存 Cookie

```bash
curl -s -c camos_cookies.txt -X POST \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"dlcv2026"}' \
  http://192.168.1.100/api/auth/login
```

### 7.2 读取系统状态

```bash
curl -s -b camos_cookies.txt http://192.168.1.100/api/system/status
```

### 7.3 发现相机

```bash
curl -s -b camos_cookies.txt -X POST \
  -H "Content-Type: application/json" \
  -d '{"timeout":2.0}' \
  http://192.168.1.100/api/gige/discover
```

### 7.4 读取相机状态

```bash
curl -s -b camos_cookies.txt http://192.168.1.100/debug/status
```

### 7.5 拉取单帧

```bash
curl -s -b camos_cookies.txt \
  -D /tmp/frame_headers.txt \
  -o /tmp/frame.jpg \
  http://192.168.1.100/preview/frame

cat /tmp/frame_headers.txt
```

输出：

```http
HTTP/1.1 200 OK
x-frame-tag: 3099023
content-length: 82074
content-type: image/jpeg
```

### 7.6 执行推理

```bash
curl -s -b camos_cookies.txt -X POST \
  http://192.168.1.100/api/capture
```

### 7.7 WebSocket 连接（Python）

```python
import asyncio
from dlcvcam import DlcvCamClient, WsClient

client = DlcvCamClient("http://192.168.1.100")
client.login("admin", "dlcv2026")

ws_client = WsClient(client.base_url, client.access_token)

async def main():
    async for frame in ws_client.listen_async():
        if frame.camos:
            print("fps", frame.camos.fps)
        if frame.flow_update:
            print("result", frame.flow_update.okng, "tag", frame.flow_update.frame_tag)

asyncio.run(main())
```

---

## 8. 附录：演示入口与实现对应关系

| 入口 | 实现方式 |
|---|---|
| `main.py`（`start.bat`） | 直接使用 `requests` / `websockets` / `gvcp_discovery` 的原始 Demo |
| `demo.py` | 使用 `dlcvcam` 封装的同等实现，逐项对应见下表 |
| `main_cli.py` | 使用 `requests` / `websockets` + `preview_utils` 绘制，支持无窗口保存标注图 |

| 原 `main.py` 逻辑 | 新 `demo.py` 逻辑 |
|---|---|
| `GvcpDiscoveryClient().discover()` | `client.discovery.discover_local()` |
| `requests.Session().post(/api/auth/login)` | `client.auth.login()` |
| `session.get(/preview/stream)` 手动解析 boundary | `client.preview.stream_frames()` |
| `websockets.connect(/ws)` 手动解析 json_results | `dlcvcam.WsClient.listen_sync()` |
| `extract_boxes / extract_okng / extract_summary` | `client.extract_*` / `results.extract_*` |
| `draw_boxes` | 继续复用 `preview_utils.draw_boxes` |

两个 GUI Demo 在画面先显示、结果随后到达时都基于原始帧重绘，避免旧框残留；`/ws` 不推送画面，实时预览统一使用 `/preview/stream`。

---

## 9. 依赖

`dlcvcam` 依赖：

```text
requests>=2.28.0
websockets>=11.0
```

本地 GVCP 发现额外依赖 `psutil`；Qt Demo 额外依赖：

```text
qtpy
PySide6 或 PyQt5/PyQt6
```

完整依赖见 `requirements.txt`（当前为 qtpy、PySide6、requests、websockets、psutil）。

---

## 10. 版本历史

| 适用 CamOS 版本 | 更新日期 | 说明 |
|---|---|---|
| 2026.6.23.0 | 2026-06-23 | 从 Qt Demo 抽象 dlcvcam API；覆盖认证、发现、状态、预览、推理、WebSocket；补齐接口文档与真实样例。 |
| 2026.11.10.0a0 | 2026-11-11 | 按当前设备回包同步：默认地址不再带 8000 端口；补充系统状态启动信息、相机状态预览/GPIO/用户集字段、用户设置结构；WebSocket 改为只推状态 JSON、画面统一走 MJPEG 流；修正结果解析示例与目录结构。 |
