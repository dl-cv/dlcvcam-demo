# -*- coding: utf-8 -*-
"""
GVCP 设备发现客户端（搜索器）。

可在网段内广播搜索所有 GigE Vision 相机，并解析 DISCOVERY_ACK。
"""

from __future__ import annotations

import socket
import struct
import threading
import time
from dataclasses import dataclass
from typing import List

import psutil

import gvcp_protocol as proto

GVCP_PORT = 3956


@dataclass
class DiscoveryDevice:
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


def _enum_ipv4_ifaces() -> List[tuple[str, str]]:
    """返回 [(iface_name, ipv4_addr), ...]，跳过回环和未启用网卡。"""
    results: List[tuple[str, str]] = []
    stats = psutil.net_if_stats()
    addrs = psutil.net_if_addrs()
    for name, addr_list in addrs.items():
        st = stats.get(name)
        if not st or not st.isup or name == "lo" or name.startswith("lo"):
            continue
        for addr in addr_list:
            if addr.family == socket.AF_INET:
                results.append((name, addr.address))
                break
    return results


class GvcpDiscoveryClient:
    """
    GigE Vision 设备搜索器。

    用法：
        client = GvcpDiscoveryClient()
        devices = client.discover(timeout=2.0)
        for d in devices:
            print(d.ip, d.model, d.serial)
    """

    def __init__(self, port: int = GVCP_PORT):
        self._port = port

    @staticmethod
    def _get_broadcast(ip: str) -> str:
        try:
            stats = psutil.net_if_stats()
            addrs = psutil.net_if_addrs()
            for name, addr_list in addrs.items():
                st = stats.get(name)
                if not st or not st.isup or name == "lo" or name.startswith("lo"):
                    continue
                for addr in addr_list:
                    if addr.family == socket.AF_INET and addr.address == ip:
                        if addr.broadcast:
                            return addr.broadcast
                        if addr.netmask:
                            ip_int = struct.unpack("!I", socket.inet_aton(ip))[0]
                            mask_int = struct.unpack("!I", socket.inet_aton(addr.netmask))[0]
                            bc_int = ip_int | (~mask_int & 0xFFFFFFFF)
                            return socket.inet_ntoa(struct.pack("!I", bc_int))
            # 兜底：假设 /24
            ip_int = struct.unpack("!I", socket.inet_aton(ip))[0]
            return socket.inet_ntoa(struct.pack("!I", (ip_int & 0xFFFFFF00) | 0xFF))
        except Exception:
            return "255.255.255.255"

    def discover(self, timeout: float = 2.0) -> List[DiscoveryDevice]:
        ifaces = _enum_ipv4_ifaces()
        if not ifaces:
            return []

        results: List[DiscoveryDevice] = []
        seen: set[str] = set()
        lock = threading.Lock()

        def _search_one(iface_name: str, local_ip: str) -> None:
            sock = None
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind((local_ip, 0))
                sock.settimeout(timeout)

                packet = proto.pack_gvcp_cmd_header(0x42, 0x11, proto.GVCP_DISCOVERY_CMD, 0, 1)
                bc = self._get_broadcast(local_ip)
                sock.sendto(packet, (bc, self._port))

                deadline = time.time() + timeout
                while time.time() < deadline:
                    try:
                        data, addr = sock.recvfrom(2048)
                    except socket.timeout:
                        break
                    if len(data) < 8:
                        continue
                    try:
                        status, ack, ack_len, req_id = struct.unpack(">HHHH", data[:8])
                    except struct.error:
                        continue
                    if ack != proto.GVCP_DISCOVERY_ACK or status != proto.GEV_STATUS_SUCCESS:
                        continue

                    payload = data[8:]
                    if len(payload) < proto.DISCOVERY_ACK_PAYLOAD_SIZE:
                        continue

                    dev = self._parse_discovery_payload(payload, iface_name)
                    key = f"{dev.mac}_{dev.ip}"
                    with lock:
                        if key not in seen:
                            seen.add(key)
                            results.append(dev)
            except Exception:
                pass
            finally:
                if sock is not None:
                    try:
                        sock.close()
                    except Exception:
                        pass

        threads: List[threading.Thread] = []
        for iface_name, local_ip in ifaces:
            t = threading.Thread(target=_search_one, args=(iface_name, local_ip), daemon=True)
            threads.append(t)
            t.start()

        for t in threads:
            t.join(timeout=timeout + 1.0)

        return results

    @staticmethod
    def _parse_discovery_payload(payload: bytes, iface_name: str) -> DiscoveryDevice:
        def _read_ip(data: bytes) -> str:
            return socket.inet_ntoa(data[-4:])

        def _read_str(data: bytes) -> str:
            idx = data.find(b"\x00")
            if idx != -1:
                data = data[:idx]
            return data.decode("ascii", errors="replace").strip()

        mac_bytes = payload[8:16]
        mac = ":".join(f"{b:02X}" for b in mac_bytes[:6])
        sup_ip_set = struct.unpack(">I", payload[16:20])[0]
        cur_ip_set = struct.unpack(">I", payload[20:24])[0]
        cur_ip = _read_ip(payload[24:40])
        subnet = _read_ip(payload[40:56])
        gateway = _read_ip(payload[56:72])
        vendor = _read_str(payload[72:104])
        model = _read_str(payload[104:136])
        version = _read_str(payload[136:168])
        info = _read_str(payload[168:216])
        serial = _read_str(payload[216:232])
        user_name = _read_str(payload[232:248])

        return DiscoveryDevice(
            ip=cur_ip,
            mac=mac,
            subnet_mask=subnet,
            gateway=gateway,
            vendor=vendor,
            model=model,
            version=version,
            serial=serial,
            user_name=user_name,
            manufacturer_info=info,
            cur_ip_set=cur_ip_set,
            sup_ip_set=sup_ip_set,
            discovered_on_iface=iface_name,
        )
