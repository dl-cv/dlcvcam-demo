# -*- coding: utf-8 -*-
"""相机状态、参数控制、手动触发。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import requests

from .models import (
    CameraStatus,
    CaptureResult,
    DeviceLabel,
    DetectedObject,
    InferenceResult,
    ResultByImage,
    ResultNode,
    CamosStatus,
    StorageInfo,
    TriggerStatus,
    WhiteBalanceRatio,
)


def _parse_wb_ratio(raw: Any) -> Optional[WhiteBalanceRatio]:
    if not isinstance(raw, dict):
        return None
    return WhiteBalanceRatio(
        r=int(raw.get("r", 0)),
        g=int(raw.get("g", 0)),
        b=int(raw.get("b", 0)),
    )


def _parse_capabilities(raw: Dict[str, Any]) -> Dict[str, Any]:
    from .models import CameraCapabilities

    out: Dict[str, Any] = {}
    for key, val in raw.items():
        if not isinstance(val, dict):
            continue
        out[key] = CameraCapabilities(
            name=str(val.get("name", "")),
            available=bool(val.get("available", False)),
            active=bool(val.get("active", False)),
            unit=val.get("unit"),
            minimum=val.get("minimum"),
            maximum=val.get("maximum"),
            step=val.get("step"),
            default=val.get("default"),
            value=val.get("value"),
            flags=list(val.get("flags") or []),
        )
    return out


def _parse_trigger_status(raw: Dict[str, Any]) -> TriggerStatus:
    return TriggerStatus(
        mode=str(raw.get("mode", "close")),
        supported_modes=list(raw.get("supported_modes") or []),
        last_trigger_ok=bool(raw.get("last_trigger_ok", True)),
        last_trigger_error=raw.get("last_trigger_error"),
        last_trigger_at=raw.get("last_trigger_at"),
        raw=raw.get("raw", raw),
    )


def parse_camos(raw: Dict[str, Any]) -> CamosStatus:
    from .models import CameraCapabilities, GpioOutputInfo

    caps_raw = raw.get("capabilities") or {}
    capabilities: Dict[str, CameraCapabilities] = _parse_capabilities(caps_raw)

    gpio_raw = raw.get("gpio_outputs") or {}
    gpio_outputs: Dict[str, GpioOutputInfo] = {}
    for slot, val in gpio_raw.items():
        if isinstance(val, dict):
            gpio_outputs[slot] = GpioOutputInfo(
                slot=str(val.get("slot", slot)),
                configured=bool(val.get("configured", False)),
                enabled=bool(val.get("enabled", False)),
                reserved=bool(val.get("reserved", False)),
                chip=str(val.get("chip", "")),
                offset=int(val.get("offset", 0)),
                consumer=str(val.get("consumer", "")),
                steady_mode=str(val.get("steady_mode", "idle")),
                idle_level=int(val.get("idle_level", 0)),
                busy=bool(val.get("busy", False)),
                busy_reason=val.get("busy_reason"),
                busy_until_ms=int(val.get("busy_until_ms", 0)),
                last_pulse_at_ms=int(val.get("last_pulse_at_ms", 0)),
                last_pulse_active_level=val.get("last_pulse_active_level"),
                last_pulse_width_ms=val.get("last_pulse_width_ms"),
                last_pulse_interval_ms=val.get("last_pulse_interval_ms"),
                last_pulse_count=val.get("last_pulse_count"),
                config_error=val.get("config_error"),
                last_error=val.get("last_error"),
            )

    wb = _parse_wb_ratio(raw.get("wb_ratio"))
    roi = raw.get("roi")
    if roi is not None:
        roi = [int(x) for x in roi]

    return CamosStatus(
        online=bool(raw.get("online", False)),
        is_open=bool(raw.get("is_open", False)),
        is_grabbing=bool(raw.get("is_grabbing", False)),
        fps=float(raw.get("fps", 0.0)),
        frame_seq=int(raw.get("frame_seq", 0)),
        frame_tag=int(raw.get("frame_tag", 0)),
        frame_w=int(raw.get("frame_w", 0)),
        frame_h=int(raw.get("frame_h", 0)),
        native_frame_seq=int(raw.get("native_frame_seq", 0)),
        preview_fps=float(raw.get("preview_fps", 0.0)),
        preview_fragment_fps=float(raw.get("preview_fragment_fps", 0.0)),
        preview_bps=float(raw.get("preview_bps", 0.0)),
        preview_seq=int(raw.get("preview_seq", 0)),
        preview_tag=int(raw.get("preview_tag", 0)),
        preview_protocol=str(raw.get("preview_protocol", "")),
        preview_transport=str(raw.get("preview_transport", "")),
        preview_mime_type=str(raw.get("preview_mime_type", "")),
        preview_backend=str(raw.get("preview_backend", "")),
        preview_encode_ms=float(raw.get("preview_encode_ms", 0.0)),
        encoder_backend=str(raw.get("encoder_backend", "")),
        encoder_latency_ms=float(raw.get("encoder_latency_ms", 0.0)),
        encoded_bps=float(raw.get("encoded_bps", 0.0)),
        preview_error=raw.get("preview_error"),
        jpeg_quality=int(raw.get("jpeg_quality", 95)),
        exposure_us=float(raw.get("exposure_us", 0.0)),
        gain=float(raw.get("gain", 0.0)),
        gain_value=float(raw.get("gain_value", 0.0)),
        wb_k=float(raw.get("wb_k", 0.0)),
        wb_ratio=wb,
        roi=roi,
        trigger_mode=str(raw.get("trigger_mode", "close")),
        trigger_status=_parse_trigger_status(raw.get("trigger_status") or {}),
        capabilities=capabilities,
        last_error=raw.get("last_error"),
        result_led_supported=bool(raw.get("result_led_supported", False)),
        result_led_enable=bool(raw.get("result_led_enable", False)),
        gpio_outputs=gpio_outputs,
        current_user_set=int(raw.get("current_user_set", 1)),
        default_user_set=int(raw.get("default_user_set", 1)),
        dirty=bool(raw.get("dirty", False)),
        user_sets_saved=list(raw.get("user_sets_saved") or []),
    )


def _parse_detected_objects(items: List[Dict[str, Any]]) -> List[DetectedObject]:
    return [
        DetectedObject(
            category_id=int(item.get("category_id", 0)),
            category_name=str(item.get("category_name", "")),
            score=float(item.get("score", 0.0)),
            bbox=tuple(float(x) for x in item.get("bbox", [0.0, 0.0, 0.0, 0.0])),
            metadata=dict(item.get("metadata") or {}),
        )
        for item in items
    ]


def _normalize_reason(raw_reason: Any) -> Optional[str]:
    if raw_reason is None:
        return None
    if isinstance(raw_reason, (list, tuple)):
        parts = [str(item).strip() for item in raw_reason if str(item).strip()]
        return "；".join(parts) if parts else None
    text = str(raw_reason).strip()
    return text or None


def _parse_result_by_image(raw: Dict[str, Any]) -> ResultByImage:
    return ResultByImage(
        origin_index=int(raw.get("origin_index", 0)),
        original_size=tuple(int(x) for x in raw.get("original_size", [0, 0])),
        results=_parse_detected_objects(raw.get("results") or []),
        ok=bool(raw.get("ok", False)),
        reason=_normalize_reason(raw.get("reason")),
        result_summary=raw.get("result_summary"),
    )


def _parse_result_node(raw: Dict[str, Any]) -> ResultNode:
    return ResultNode(
        by_image=[_parse_result_by_image(item) for item in raw.get("by_image") or []],
        okng=str(raw.get("okng", "NG")),
    )


def _parse_inference_result(raw: Dict[str, Any]) -> InferenceResult:
    last = _parse_result_node(raw.get("last") or {})
    by_node = {
        str(node_id): _parse_result_node(node_data)
        for node_id, node_data in (raw.get("by_node") or {}).items()
    }
    return InferenceResult(last=last, by_node=by_node)


def _parse_capture_result(raw: Dict[str, Any]) -> CaptureResult:
    from .models import InferenceSummary

    summary_raw = raw.get("summary") or {}
    summary = {
        str(node_id): InferenceSummary(
            node_id=str(node_id),
            num_images=int(data.get("num_images", 0)),
            num_results=int(data.get("num_results", 0)),
        )
        for node_id, data in summary_raw.items()
    }
    storage_raw = raw.get("storage") or {}
    storage = StorageInfo(
        enabled=bool(storage_raw.get("enabled", False)),
        attempted=bool(storage_raw.get("attempted", False)),
        saved=bool(storage_raw.get("saved", False)),
    )
    json_results = _parse_inference_result(raw.get("json_results") or {})
    json_by_node = {
        str(node_id): _parse_result_node(node_data)
        for node_id, node_data in (raw.get("json_by_node") or {}).items()
    }
    return CaptureResult(
        ok=bool(raw.get("ok", False)),
        okng=str(raw.get("okng", "NG")),
        inference_ok=bool(raw.get("inference_ok", False)),
        inference_error=raw.get("inference_error"),
        elapsed_ms=float(raw.get("elapsed_ms", 0.0)),
        inference_elapsed_ms=float(raw.get("inference_elapsed_ms", 0.0)),
        json_results=json_results,
        json_by_node=json_by_node,
        preview_images=list(raw.get("preview_images") or []),
        preview_by_node=dict(raw.get("preview_by_node") or {}),
        text_by_node=dict(raw.get("text_by_node") or {}),
        summary=summary,
        storage=storage,
        run_index=int(raw.get("run_index", 0)),
    )


class CameraClient:
    """相机状态与控制。"""

    def __init__(self, base_url: str, session: requests.Session) -> None:
        self.base_url = base_url.rstrip("/")
        self._session = session

    def get_status(self, timeout: float = 5.0) -> CameraStatus:
        """获取相机运行状态。"""
        resp = self._session.get(f"{self.base_url}/debug/status", timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        camos_raw = data.get("camos")
        camos = parse_camos(camos_raw) if isinstance(camos_raw, dict) else None
        return CameraStatus(
            started_camera=bool(data.get("started_camera", False)),
            startup_error=data.get("startup_error"),
            device_labels=list(data.get("device_labels") or []),
            last_frame_at=float(data.get("last_frame_at", 0.0)),
            camos=camos,
        )

    def get_devices(self, timeout: float = 5.0) -> List[DeviceLabel]:
        """枚举本机 V4L2 视频设备。"""
        resp = self._session.get(f"{self.base_url}/debug/devices", timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        return [
            DeviceLabel(
                index=int(item.get("index", 0)),
                label=str(item.get("label", "")),
                device_path=str(item.get("device_path", "")),
                control_path=str(item.get("control_path", "")),
            )
            for item in data.get("devices") or []
        ]

    def restart(self, timeout: float = 15.0) -> Dict[str, Any]:
        """重启相机服务。"""
        resp = self._session.post(f"{self.base_url}/debug/restart", timeout=timeout)
        resp.raise_for_status()
        return resp.json()

    def trigger_once(self, timeout: float = 10.0) -> Dict[str, Any]:
        """软触发一次拍照。"""
        resp = self._session.post(f"{self.base_url}/debug/trigger_once", timeout=timeout)
        resp.raise_for_status()
        return resp.json()

    def capture(self, timeout: float = 30.0) -> CaptureResult:
        """执行一次取图+推理+存图周期。

        实际行为由相机当前 ``flow_config`` 决定：

        - ``run_mode=manual``：只推理，按 storage.decision 决定是否存图。
        - ``run_mode=capture``：强制保存当前帧。
        """
        resp = self._session.post(f"{self.base_url}/api/capture", timeout=timeout)
        resp.raise_for_status()
        return _parse_capture_result(resp.json())

    def save_frame(self, force: bool = True, timeout: float = 30.0) -> CaptureResult:
        """保存当前帧，不执行流程。

        Args:
            force: 为 True 时绕过 OK/NG 决策过滤，强制保存。
        """
        resp = self._session.post(
            f"{self.base_url}/api/save_frame",
            json={"force": force},
            timeout=timeout,
        )
        resp.raise_for_status()
        return _parse_capture_result(resp.json())
