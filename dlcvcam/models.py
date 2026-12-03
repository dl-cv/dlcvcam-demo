# -*- coding: utf-8 -*-
"""dlcvcam 数据模型。

所有模型均基于 CamOS 后端真实返回 JSON 设计，字段名与后端保持一致，
同时提供类型提示和便捷属性。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class AuthInfo:
    """登录返回信息。"""

    success: bool
    username: str
    role: str


@dataclass
class DeviceInfo:
    """GigE Vision 发现协议返回的单台相机信息。"""

    ip: str
    mac: str
    subnet_mask: str
    gateway: str
    vendor: str
    model: str
    version: str
    serial: str
    user_name: str
    manufacturer_info: str
    cur_ip_set: int
    sup_ip_set: int
    discovered_on_iface: str

    @property
    def base_url(self) -> str:
        """根据 IP 构造默认 HTTP 入口，例如 ``http://192.168.1.100``。"""
        return f"http://{self.ip}"

    @property
    def display_name(self) -> str:
        """用于下拉框展示的简短名称。"""
        return f"{self.user_name or '未知用户'}  {self.ip}  ({self.serial or '无序列号'})"


@dataclass
class GigeDiscoveryResponse:
    """``POST /api/gige/discover`` 返回。"""

    devices: List[DeviceInfo]


@dataclass
class WhiteBalanceRatio:
    """白平衡比值。"""

    r: int
    g: int
    b: int


@dataclass
class TriggerStatus:
    """相机触发状态。"""

    mode: str
    supported_modes: List[str]
    last_trigger_ok: bool
    last_trigger_error: Optional[str]
    last_trigger_at: Optional[float]
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class CameraCapabilities:
    """相机能力描述（曝光、增益、白平衡等）。"""

    name: str
    available: bool
    active: bool
    unit: Optional[str]
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    step: Optional[float] = None
    default: Optional[float] = None
    value: Optional[Any] = None
    flags: List[str] = field(default_factory=list)

    # 后端同时返回 minimum/maximum 与 min/max，这里提供兼容属性
    @property
    def min(self) -> Optional[float]:
        return self.minimum

    @property
    def max(self) -> Optional[float]:
        return self.maximum


@dataclass
class GpioOutputInfo:
    """GPIO 输出通道信息。"""

    slot: str
    configured: bool
    enabled: bool
    reserved: bool
    chip: str
    offset: int
    consumer: str
    steady_mode: str
    idle_level: int
    busy: bool
    busy_reason: Optional[str]
    busy_until_ms: int
    last_pulse_at_ms: int
    last_pulse_active_level: Optional[int]
    last_pulse_width_ms: Optional[float]
    last_pulse_interval_ms: Optional[float]
    last_pulse_count: Optional[int]
    config_error: Optional[str]
    last_error: Optional[str]


@dataclass
class CamosStatus:
    """``/debug/status`` 和 WebSocket 中 ``camos`` 字段的详细状态。"""

    online: bool
    is_open: bool
    is_grabbing: bool
    fps: float
    frame_seq: int
    frame_tag: int
    frame_w: int
    frame_h: int
    native_frame_seq: int
    preview_fps: float
    preview_fragment_fps: float
    preview_bps: float
    preview_seq: int
    preview_tag: int
    preview_protocol: str
    preview_transport: str
    preview_mime_type: str
    preview_backend: str
    preview_encode_ms: float
    encoder_backend: str
    encoder_latency_ms: float
    encoded_bps: float
    preview_error: Optional[str]
    jpeg_quality: int
    exposure_us: float
    gain: float
    gain_value: float
    wb_k: float
    wb_ratio: Optional[WhiteBalanceRatio]
    roi: Optional[List[int]]
    trigger_mode: str
    trigger_status: TriggerStatus
    capabilities: Dict[str, CameraCapabilities]
    last_error: Optional[str]
    result_led_supported: bool = False
    result_led_enable: bool = False
    gpio_outputs: Dict[str, GpioOutputInfo] = field(default_factory=dict)
    current_user_set: int = 1
    default_user_set: int = 1
    dirty: bool = False
    user_sets_saved: List[int] = field(default_factory=list)


@dataclass
class CameraStatus:
    """``GET /debug/status`` 返回。"""

    started_camera: bool
    startup_error: Optional[str]
    device_labels: List[str]
    last_frame_at: float
    camos: Optional[CamosStatus]


@dataclass
class DeviceLabel:
    """``GET /debug/devices`` 返回的本地 V4L2 设备。"""

    index: int
    label: str
    device_path: str
    control_path: str


@dataclass
class PreviewConfig:
    """``GET /preview/config`` 返回。"""

    protocol: str
    transport: str
    mime_type: str
    backend: str
    stream_url: str
    frame_url: str
    last_error: Optional[str]


@dataclass
class PreviewFrame:
    """单帧预览图像。"""

    data: bytes
    mime_type: str
    frame_tag: int
    timestamp_ns: Optional[int] = None


@dataclass
class DetectedObject:
    """单个检测目标。"""

    category_id: int
    category_name: str
    score: float
    bbox: Tuple[float, float, float, float]
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ResultByImage:
    """按图像聚合的推理结果。"""

    origin_index: int
    original_size: Tuple[int, int]
    results: List[DetectedObject]
    ok: bool
    reason: Optional[str]
    result_summary: Optional[str] = None


@dataclass
class ResultNode:
    """单个节点（node）的推理结果。"""

    by_image: List[ResultByImage]
    okng: str

    @property
    def ok(self) -> bool:
        return self.okng == "OK"


@dataclass
class ResultByNode:
    """``json_results.by_node``，key 为节点 ID 字符串。"""

    nodes: Dict[str, ResultNode]


@dataclass
class InferenceResult:
    """单次推理结果聚合。"""

    last: ResultNode
    by_node: Dict[str, ResultNode]

    @property
    def okng(self) -> str:
        return self.last.okng

    @property
    def ok(self) -> bool:
        return self.okng == "OK"

    @property
    def boxes(self) -> List[DetectedObject]:
        """快捷方式：取最后一帧图像上的全部检测框。"""
        if not self.last.by_image:
            return []
        return self.last.by_image[0].results


@dataclass
class StorageInfo:
    """存图状态。"""

    enabled: bool
    attempted: bool
    saved: bool


@dataclass
class InferenceSummary:
    """流程各节点摘要。"""

    node_id: str
    num_images: int
    num_results: int


@dataclass
class CaptureResult:
    """``POST /api/capture`` 返回。"""

    ok: bool
    okng: str
    inference_ok: bool
    inference_error: Optional[str]
    elapsed_ms: float
    inference_elapsed_ms: float
    json_results: InferenceResult
    json_by_node: Dict[str, ResultNode]
    preview_images: List[Any]
    preview_by_node: Dict[str, Any]
    text_by_node: Dict[str, Any]
    summary: Dict[str, InferenceSummary]
    storage: StorageInfo
    run_index: int

    @property
    def boxes(self) -> List[DetectedObject]:
        return self.json_results.boxes


@dataclass
class FlowUpdate:
    """WebSocket 推送的推理结果更新。"""

    id: int
    ok: bool
    frame_seq: int
    frame_tag: int
    graph_name: str
    elapsed_ms: float
    inference_ok: bool
    json_results: InferenceResult
    storage: StorageInfo
    error: Optional[str]
    ts_ms: int
    infer_fps: Optional[float]
    frame_timestamp_ns: Optional[int] = None

    @property
    def okng(self) -> str:
        """整体判定结果，取自 ``json_results``。"""
        return self.json_results.okng if self.json_results else ("OK" if self.ok else "NG")


@dataclass
class SystemStatus:
    """``GET /api/system/status`` 返回。"""

    system_name: str
    system_version: str
    cpu_temp_c: Optional[float]
    device_time: str
    ts: float
    app_version: str


@dataclass
class NetworkInterface:
    """单个网卡信息。"""

    name: str
    mac: Optional[str]
    operstate: Optional[str]
    mtu: Optional[int]
    speed_mbps: Optional[int]
    is_wireless: bool
    ipv4: List[str]
    ipv6: List[str]
    ssid: Optional[str] = None
    signal_dbm: Optional[float] = None


@dataclass
class NetworkInfo:
    """``GET /api/system/network`` 返回。"""

    hostname: str
    default_iface: Optional[str]
    default_gateway: Optional[str]
    dns: List[str]
    interfaces: List[NetworkInterface]
    platform: str
    ts: float


@dataclass
class UserSettings:
    """``GET /api/user_settings`` 返回。"""

    path: str
    settings: Dict[str, Any]
    version: int
    updated_at_ms: int


@dataclass
class WsStatusFrame:
    """WebSocket ``/ws`` 单条状态帧。"""

    camos: Optional[CamosStatus]
    stream_fps: float
    stream_bps: float
    ai_data: List[Any]
    flow_update: Optional[FlowUpdate]
    preview_frame: Optional[PreviewFrame]
