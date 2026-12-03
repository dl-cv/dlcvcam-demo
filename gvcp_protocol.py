# -*- coding: utf-8 -*-
"""
GVCP (GigE Vision Control Protocol) 包解析与构造。

纯标准库实现，大端序 (network byte order)。
仅保留 DISCOVERY 相关常量与协议封装。
"""

from __future__ import annotations

import struct
from typing import List, Tuple

GVCP_DISCOVERY_CMD = 0x0002
GVCP_DISCOVERY_ACK = 0x0003

GEV_STATUS_SUCCESS = 0x0000

GVCP_HEADER_SIZE = 8


def pack_gvcp_cmd_header(key: int, flag: int, cmd: int, length: int, req_id: int) -> bytes:
    return struct.pack("!BBHHH", key, flag, cmd, length, req_id)


def pack_gvcp_ack_header(status: int, ack: int, length: int, req_id: int) -> bytes:
    return struct.pack(">HHHH", status, ack, length, req_id)


DISCOVERY_ACK_PAYLOAD_SIZE = 248


def build_discovery_ack(
    req_id: int,
    *,
    spec_version: int = 0x00020001,
    device_mode: int = 0x00000001,
    mac: bytes = b"\x00\x1a\x2b\x3c\x4d\x5e\x00\x00",
    supported_ip_set: int = 0x00000007,
    current_ip_set: int = 0x00000005,
    current_ip: str = "192.168.1.100",
    subnet_mask: str = "255.255.255.0",
    gateway: str = "192.168.1.1",
    manufacturer_name: str = "DLCV",
    model_name: str = "DLCVCAM",
    device_version: str = "1.0.0",
    manufacturer_info: str = "DLCV SmartCam",
    serial_number: str = "SN00000001",
    user_defined_name: str = "DLCV-CAM",
) -> bytes:
    """构造 DISCOVERY_ACK 完整包（header + payload）。"""

    def _pad_ip(ip: str) -> bytes:
        b = __import__("socket").inet_aton(ip)
        return b.rjust(16, b"\x00")

    def _pad_str(s: str, size: int) -> bytes:
        return s.encode("ascii", errors="replace")[:size].ljust(size, b"\x00")

    payload = struct.pack(
        "!II8sII16s16s16s32s32s32s48s16s16s",
        spec_version,
        device_mode,
        mac,
        supported_ip_set,
        current_ip_set,
        _pad_ip(current_ip),
        _pad_ip(subnet_mask),
        _pad_ip(gateway),
        _pad_str(manufacturer_name, 32),
        _pad_str(model_name, 32),
        _pad_str(device_version, 32),
        _pad_str(manufacturer_info, 48),
        _pad_str(serial_number, 16),
        _pad_str(user_defined_name, 16),
    )

    header = pack_gvcp_ack_header(GEV_STATUS_SUCCESS, GVCP_DISCOVERY_ACK, len(payload), req_id)
    return header + payload
