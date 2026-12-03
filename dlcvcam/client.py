# -*- coding: utf-8 -*-
"""dlcvcam 统一入口：DlcvCamClient。"""

from __future__ import annotations

from typing import Any, Dict, Optional

import requests

from .auth import AuthClient
from .camera import CameraClient
from .discovery import DiscoveryClient
from .models import NetworkInfo, NetworkInterface, SystemStatus, UserSettings
from .preview import PreviewClient
from .results import extract_boxes, extract_okng, extract_summary


class DlcvCamClient:
    """CamOS 智能相机 HTTP API 客户端。"""

    def __init__(self, base_url: str, session: Optional[requests.Session] = None) -> None:
        self.base_url = base_url.rstrip("/")
        self._session = session or requests.Session()

        self.auth = AuthClient(self.base_url, self._session)
        self.discovery = DiscoveryClient(self.base_url, self._session)
        self.camera = CameraClient(self.base_url, self._session)
        self.preview = PreviewClient(self.base_url, self._session)

    @property
    def access_token(self) -> Optional[str]:
        """当前登录 token，供 WebSocket 使用。"""
        return self.auth.access_token

    @property
    def is_logged_in(self) -> bool:
        """会话中是否存在 access_token Cookie。"""
        return self.access_token is not None

    # ------------------------------------------------------------------
    # 便捷方法
    # ------------------------------------------------------------------

    def login(self, username: str = "admin", password: str = "dlcv2026", timeout: float = 5.0) -> None:
        """快捷登录。"""
        self.auth.login(username, password, timeout)

    def get_system_status(self, timeout: float = 5.0) -> SystemStatus:
        """获取系统状态。"""
        resp = self._session.get(f"{self.base_url}/api/system/status", timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        return SystemStatus(
            system_name=str(data.get("system_name", "")),
            system_version=str(data.get("system_version", "")),
            cpu_temp_c=data.get("cpu_temp_c"),
            device_time=str(data.get("device_time", "")),
            ts=float(data.get("ts", 0.0)),
            app_version=str(data.get("app_version", "")),
        )

    def get_network_info(self, timeout: float = 5.0) -> NetworkInfo:
        """获取网络信息。"""
        resp = self._session.get(f"{self.base_url}/api/system/network", timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        interfaces = [
            NetworkInterface(
                name=str(item.get("name", "")),
                mac=item.get("mac"),
                operstate=item.get("operstate"),
                mtu=item.get("mtu"),
                speed_mbps=item.get("speed_mbps"),
                is_wireless=bool(item.get("is_wireless", False)),
                ipv4=list(item.get("ipv4") or []),
                ipv6=list(item.get("ipv6") or []),
                ssid=item.get("ssid"),
                signal_dbm=item.get("signal_dbm"),
            )
            for item in data.get("interfaces") or []
        ]
        return NetworkInfo(
            hostname=str(data.get("hostname", "")),
            default_iface=data.get("default_iface"),
            default_gateway=data.get("default_gateway"),
            dns=list(data.get("dns") or []),
            interfaces=interfaces,
            platform=str(data.get("platform", "")),
            ts=float(data.get("ts", 0.0)),
        )

    def get_user_settings(self, timeout: float = 5.0) -> UserSettings:
        """获取用户设置。"""
        resp = self._session.get(f"{self.base_url}/api/user_settings", timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        settings = dict(data.get("settings") or {})
        return UserSettings(
            path=str(data.get("path", "")),
            settings=settings,
            version=int(settings.get("version", 0)),
            updated_at_ms=int(settings.get("updated_at_ms", 0)),
        )

    def get_monitor_info(self, timeout: float = 5.0) -> Dict[str, Any]:
        """获取系统监控元信息。"""
        resp = self._session.get(f"{self.base_url}/api/system/monitor/info", timeout=timeout)
        resp.raise_for_status()
        return resp.json()

    # ------------------------------------------------------------------
    # 结果解析工具，保持与旧 demo 一致
    # ------------------------------------------------------------------

    def extract_boxes(self, result: Any) -> List[Tuple[List[int], str]]:
        return extract_boxes(result)

    def extract_okng(self, result: Any) -> str:
        return extract_okng(result)

    def extract_summary(self, result: Any) -> str:
        return extract_summary(result)
