# -*- coding: utf-8 -*-
"""WebSocket ``/ws`` 实时状态与结果订阅。"""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any, AsyncIterator, Callable, Dict, Optional

from websockets.legacy.client import connect

from .camera import _parse_detected_objects, _parse_inference_result, parse_camos
from .models import FlowUpdate, PreviewFrame, WsStatusFrame


def _parse_preview_frame(pb64: str, tag: int) -> Optional[PreviewFrame]:
    if not pb64 or not isinstance(pb64, str):
        return None
    try:
        _, b64data = pb64.split(",", 1)
        raw = base64.b64decode(b64data)
        # 从 data URL 前缀解析 MIME
        mime = "image/jpeg"
        if pb64.startswith("data:"):
            mime = pb64.split(";", 1)[0][5:] or mime
        return PreviewFrame(data=raw, mime_type=mime, frame_tag=tag)
    except Exception:
        return None


def _parse_flow_update(raw: Dict[str, Any]) -> FlowUpdate:
    json_results = _parse_inference_result(raw.get("json_results") or {})
    storage_raw = raw.get("storage") or {}
    from .models import StorageInfo

    storage = StorageInfo(
        enabled=bool(storage_raw.get("enabled", False)),
        attempted=bool(storage_raw.get("attempted", False)),
        saved=bool(storage_raw.get("saved", False)),
    )
    frame_timestamp_ns = None
    try:
        frame_timestamp_ns = int(raw.get("frame_timestamp_ns"))
    except (ValueError, TypeError):
        pass
    return FlowUpdate(
        id=int(raw.get("id", 0)),
        ok=bool(raw.get("ok", False)),
        frame_seq=int(raw.get("frame_seq", 0)),
        frame_tag=int(raw.get("frame_tag", 0)),
        graph_name=str(raw.get("graph_name", "")),
        elapsed_ms=float(raw.get("elapsed_ms") or 0.0),
        inference_ok=bool(raw.get("inference_ok", False)),
        json_results=json_results,
        storage=storage,
        error=raw.get("error"),
        ts_ms=int(raw.get("ts_ms", 0)),
        infer_fps=raw.get("infer_fps"),
        frame_timestamp_ns=frame_timestamp_ns,
    )


def _parse_ws_frame(data: Dict[str, Any]) -> WsStatusFrame:
    camos_raw = data.get("camos")
    camos = parse_camos(camos_raw) if isinstance(camos_raw, dict) else None

    flow_update_raw = data.get("flow_update")
    flow_update = _parse_flow_update(flow_update_raw) if isinstance(flow_update_raw, dict) else None

    preview_frame = None
    pb64 = data.get("preview_frame")
    ptag = int(data.get("preview_frame_tag", -1))
    if pb64:
        preview_frame = _parse_preview_frame(pb64, ptag)

    return WsStatusFrame(
        camos=camos,
        stream_fps=float(data.get("stream_fps", 0.0)),
        stream_bps=float(data.get("stream_bps", 0.0)),
        ai_data=list(data.get("ai_data") or []),
        flow_update=flow_update,
        preview_frame=preview_frame,
    )


class WsClient:
    """CamOS ``/ws`` WebSocket 客户端封装。"""

    def __init__(self, base_url: str, access_token: Optional[str] = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.ws_url = self.base_url.replace("http", "ws") + "/ws"
        self.access_token = access_token

    def _headers(self) -> Dict[str, str]:
        if self.access_token:
            return {"Authorization": f"Bearer {self.access_token}"}
        return {}

    async def listen_async(
        self,
        open_timeout: float = 5.0,
        recv_timeout: Optional[float] = 1.0,
    ) -> AsyncIterator[WsStatusFrame]:
        """异步生成器：持续接收并解析 WebSocket 消息。

        Args:
            open_timeout: 连接超时秒数。
            recv_timeout: 单条消息接收超时；超时后生成器继续等待，不结束。

        Yields:
            WsStatusFrame: 解析后的状态帧。
        """
        async with connect(
            self.ws_url, open_timeout=open_timeout, extra_headers=self._headers()
        ) as ws:
            while True:
                try:
                    if recv_timeout is not None:
                        msg = await asyncio.wait_for(ws.recv(), timeout=recv_timeout)
                    else:
                        msg = await ws.recv()
                except asyncio.TimeoutError:
                    continue

                try:
                    data = json.loads(msg)
                except json.JSONDecodeError:
                    continue

                if isinstance(data, dict):
                    yield _parse_ws_frame(data)

    def listen_sync(
        self,
        on_frame: Callable[[WsStatusFrame], None],
        on_error: Optional[Callable[[Exception], None]] = None,
        open_timeout: float = 5.0,
        recv_timeout: float = 1.0,
        stop_event: Optional[Any] = None,
    ) -> None:
        """同步阻塞接口：在内部启动事件循环，通过回调消费状态帧。

        适合在 GUI 后台线程（如 QThread.run）中调用。

        Args:
            on_frame: 收到状态帧时的回调。
            on_error: 异常回调。
            open_timeout: 连接超时。
            recv_timeout: 接收超时。
            stop_event: 任何具有 ``is_set()`` 方法的对象；设置后停止监听。
        """

        async def _loop() -> None:
            async for frame in self.listen_async(open_timeout=open_timeout, recv_timeout=recv_timeout):
                try:
                    on_frame(frame)
                except Exception:
                    pass
                if stop_event is not None and stop_event.is_set():
                    break

        try:
            asyncio.run(_loop())
        except Exception as exc:
            if on_error is not None:
                on_error(exc)
            raise
