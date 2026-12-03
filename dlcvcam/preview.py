# -*- coding: utf-8 -*-
"""实时预览：配置、单帧、MJPEG 流。"""

from __future__ import annotations

from typing import Any, Dict, Iterator, Optional

import requests

from .models import PreviewConfig, PreviewFrame


class PreviewClient:
    """预览相关接口。"""

    def __init__(self, base_url: str, session: requests.Session) -> None:
        self.base_url = base_url.rstrip("/")
        self._session = session

    def get_config(self, timeout: float = 5.0) -> PreviewConfig:
        """查询当前预览配置。"""
        resp = self._session.get(f"{self.base_url}/preview/config", timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        return PreviewConfig(
            protocol=str(data.get("protocol", "")),
            transport=str(data.get("transport", "mjpeg")),
            mime_type=str(data.get("mime_type", "image/jpeg")),
            backend=str(data.get("backend", "")),
            stream_url=str(data.get("stream_url", "/preview/stream")),
            frame_url=str(data.get("frame_url", "/preview/frame")),
            last_error=data.get("last_error"),
        )

    def get_frame(self, timeout: float = 5.0) -> PreviewFrame:
        """拉取最新单帧 JPEG。"""
        resp = self._session.get(f"{self.base_url}/preview/frame", timeout=timeout)
        resp.raise_for_status()
        tag = -1
        try:
            tag = int(resp.headers.get("X-Frame-Tag", -1))
        except (ValueError, TypeError):
            pass
        timestamp_ns = None
        try:
            timestamp_ns = int(resp.headers.get("X-Frame-Timestamp-Ns"))
        except (ValueError, TypeError):
            pass
        return PreviewFrame(
            data=resp.content,
            mime_type=str(resp.headers.get("Content-Type", "image/jpeg")),
            frame_tag=tag,
            timestamp_ns=timestamp_ns,
        )

    def stream_frames(
        self,
        transport: Optional[str] = None,
        timeout: float = 10.0,
    ) -> Iterator[PreviewFrame]:
        """拉取 MJPEG 流并逐帧解析。

        Args:
            transport: 兼容字段；保留字符串参数，后端现行统一按 MJPEG 处理。
            timeout: 建立连接时的超时秒数。

        Yields:
            PreviewFrame: 每一帧图像、frame_tag 与 Unix 纳秒时间戳 timestamp_ns。
        """
        params: Dict[str, Any] = {}
        if transport:
            params["transport"] = transport
        url = f"{self.base_url}/preview/stream"
        boundary = b"--frame"
        with self._session.get(url, params=params, stream=True, timeout=timeout) as resp:
            resp.raise_for_status()
            buf = b""
            for chunk in resp.iter_content(chunk_size=8192):
                buf += chunk
                while True:
                    start = buf.find(boundary)
                    if start < 0:
                        break
                    end = buf.find(boundary, start + len(boundary))
                    if end < 0:
                        break
                    part = buf[start:end]
                    buf = buf[end:]
                    header_end = part.find(b"\r\n\r\n")
                    if header_end < 0:
                        continue
                    headers = part[:header_end].decode("utf-8", errors="ignore")
                    body = part[header_end + 4 :]
                    if body.endswith(b"\r\n"):
                        body = body[:-2]

                    content_length: Optional[int] = None
                    frame_tag = -1
                    timestamp_ns = None
                    mime_type = "image/jpeg"
                    for line in headers.splitlines():
                        key, _, value = line.partition(":")
                        k = key.strip().lower()
                        v = value.strip()
                        if k == "content-length":
                            try:
                                content_length = int(v)
                            except ValueError:
                                pass
                        elif k == "x-frame-tag":
                            try:
                                frame_tag = int(v)
                            except ValueError:
                                pass
                        elif k == "x-frame-timestamp-ns":
                            try:
                                timestamp_ns = int(v)
                            except ValueError:
                                pass
                        elif k == "content-type":
                            mime_type = v

                    if content_length is not None:
                        body = body[:content_length]
                    if body:
                        yield PreviewFrame(
                            data=body, mime_type=mime_type, frame_tag=frame_tag,
                            timestamp_ns=timestamp_ns,
                        )
