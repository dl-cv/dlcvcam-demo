# -*- coding: utf-8 -*-
"""dlcvcam — CamOS 智能相机 HTTP/WebSocket API 封装。"""

from __future__ import annotations

from .client import DlcvCamClient
from .models import (
    AuthInfo,
    CameraCapabilities,
    CameraStatus,
    DetectedObject,
    DeviceInfo,
    FlowUpdate,
    GigeDiscoveryResponse,
    InferenceResult,
    InferenceSummary,
    NetworkInfo,
    PreviewConfig,
    PreviewFrame,
    ResultByImage,
    ResultByNode,
    ResultNode,
    CamosStatus,
    StorageInfo,
    SystemStatus,
    TriggerStatus,
    UserSettings,
    WhiteBalanceRatio,
    WsStatusFrame,
)
from .ws import WsClient

__all__ = [
    "DlcvCamClient",
    "WsClient",
    # models
    "AuthInfo",
    "CameraCapabilities",
    "CameraStatus",
    "DetectedObject",
    "DeviceInfo",
    "FlowUpdate",
    "GigeDiscoveryResponse",
    "InferenceResult",
    "InferenceSummary",
    "NetworkInfo",
    "PreviewConfig",
    "PreviewFrame",
    "ResultByImage",
    "ResultByNode",
    "ResultNode",
    "CamosStatus",
    "StorageInfo",
    "SystemStatus",
    "TriggerStatus",
    "UserSettings",
    "WhiteBalanceRatio",
    "WsStatusFrame",
]

__version__ = "1.0.0"
