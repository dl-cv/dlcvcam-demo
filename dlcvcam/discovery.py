# -*- coding: utf-8 -*-
"""设备发现：本地 GVCP 广播 或 HTTP 代理发现。"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List

import requests

# 允许从 dlcvcam 包内部导入项目根目录下的 gvcp_discovery
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

try:
    from gvcp_discovery import DiscoveryDevice, GvcpDiscoveryClient
except Exception as exc:  # pragma: no cover - 演示包在无依赖环境可能缺失
    raise ImportError(
        "gvcp_discovery 模块未找到，请确保仓库根目录的 gvcp_discovery.py 存在"
    ) from exc

from .models import DeviceInfo


def _to_device_info(d: DiscoveryDevice) -> DeviceInfo:
    return DeviceInfo(
        ip=d.ip,
        mac=d.mac,
        subnet_mask=d.subnet_mask,
        gateway=d.gateway,
        vendor=d.vendor,
        model=d.model,
        version=d.version,
        serial=d.serial,
        user_name=d.user_name,
        manufacturer_info=d.manufacturer_info,
        cur_ip_set=d.cur_ip_set,
        sup_ip_set=d.sup_ip_set,
        discovered_on_iface=d.discovered_on_iface,
    )


class DiscoveryClient:
    """设备发现客户端。"""

    def __init__(self, base_url: str, session: requests.Session) -> None:
        self.base_url = base_url.rstrip("/")
        self._session = session

    def discover_local(self, timeout: float = 2.0, filter_dlcv: bool = True) -> List[DeviceInfo]:
        """本地广播发现 GigE Vision 相机。

        该方法直接在运行 demo 的电脑上发送 GVCP DISCOVERY 广播包，
        不依赖目标相机 HTTP 服务是否已启动。

        Args:
            timeout: 等待响应时间，单位秒。
            filter_dlcv: 为 True 时仅保留型号名包含 ``DLCV`` 的相机。

        Returns:
            发现的相机列表。
        """
        devices = GvcpDiscoveryClient().discover(timeout=timeout)
        infos = [_to_device_info(d) for d in devices]
        if filter_dlcv:
            infos = [d for d in infos if "DLCV" in (d.model or "").upper()]
        return infos

    def discover_http(self, timeout: float = 2.0) -> List[DeviceInfo]:
        """通过已登录相机的后端代理发现。

        要求 ``session`` 已完成登录。适合 Windows 虚拟机或无法直接发送广播的环境。
        """
        resp = self._session.post(
            f"{self.base_url}/api/gige/discover",
            json={"timeout": timeout},
            timeout=max(timeout + 3.0, 10.0),
        )
        resp.raise_for_status()
        return [DeviceInfo(**item) for item in resp.json()]
