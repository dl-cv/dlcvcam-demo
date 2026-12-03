# -*- coding: utf-8 -*-
"""CamOS 实时预览 + 推理结果可视化（命令行版）。

用法示例：
    # 只打印结果、保存一帧标注图（默认 annotated_preview.jpg）
    python main_cli.py --url ws://192.168.1.100/ws -o out.jpg --duration 5

    # 打开 Qt 窗口实时显示
    python main_cli.py --url ws://192.168.1.100/ws --show

功能：
- 自动登录 CamOS，通过 MJPEG 获取画面，通过 /ws 获取 flow_update。
- 按 frame_tag 将推理结果与画面帧级对齐。
- 在画面上用 Qt 绘制检测框、label、result_summary。
- 打印检测到目标的文字摘要（如 "检测到2个logo\nlogo，..."）。
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import sys
import urllib.parse
from typing import Any, Dict, Optional, Tuple

import requests
from websockets.legacy.client import connect

from qtpy.QtCore import Qt, QThread, Signal
from qtpy.QtGui import QImage, QPainter, QPixmap
from qtpy.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from preview_utils import draw_overlay, extract_boxes, extract_summary, extract_okng, extract_reason
from main import MjpegThread

DEFAULT_USERNAME = "admin"
DEFAULT_PASSWORD = "dlcv2026"


def _build_cli_summary(fr: Dict[str, Any], json_results: Any) -> str:
    """组合流程判定原因与检测摘要文本。"""
    reason = extract_reason(json_results)
    if not reason and fr.get("reason"):
        raw = fr.get("reason")
        if isinstance(raw, (list, tuple)):
            reason = "；".join(str(x).strip() for x in raw if str(x).strip())
        else:
            reason = str(raw).strip()
    base_summary = extract_summary(json_results)
    if reason and base_summary:
        return f"判定原因：{reason}\n{base_summary}"
    if reason:
        return f"判定原因：{reason}"
    return base_summary


def http_url_from_ws(ws_url: str) -> str:
    """ws://host:port/ws -> http://host:port"""
    parsed = urllib.parse.urlparse(ws_url)
    scheme = "https" if parsed.scheme == "wss" else "http"
    return urllib.parse.urlunparse((scheme, parsed.netloc, "", "", "", ""))


def login(http_url: str, username: str, password: str) -> str:
    """登录 CamOS，返回 access_token cookie 值。"""
    session = requests.Session()
    resp = session.post(
        f"{http_url.rstrip('/')}/api/auth/login",
        json={"username": username, "password": password},
        timeout=5,
    )
    resp.raise_for_status()
    token = session.cookies.get("access_token")
    if not token:
        raise RuntimeError("登录成功但未返回 access_token cookie")
    return token


class WsWorker(QThread):
    """在独立线程中跑 WebSocket 循环，通过信号把数据抛给 GUI/主线程。"""

    preview = Signal(QImage, int)  # image, preview_frame_tag
    result = Signal(int, str, object, str)  # frame_tag, okng, json_results, summary
    log = Signal(str)

    def __init__(
        self,
        ws_url: str,
        token: str,
        duration: Optional[float] = None,
        max_results: Optional[int] = None,
        parent: Optional[Any] = None,
    ) -> None:
        super().__init__(parent)
        self.ws_url = ws_url
        self.token = token
        self.duration = duration
        self.max_results = max_results
        self._stop = False

    def stop(self) -> None:
        self._stop = True
        self.wait(2000)

    def run(self) -> None:
        async def _loop() -> None:
            headers: Dict[str, str] = {}
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
            async with connect(
                self.ws_url, extra_headers=headers, open_timeout=5
            ) as ws:
                start = asyncio.get_event_loop().time()
                result_count = 0
                while not self._stop:
                    if self.duration is not None:
                        elapsed = asyncio.get_event_loop().time() - start
                        if elapsed >= self.duration:
                            break
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=1.0)
                    except asyncio.TimeoutError:
                        continue

                    try:
                        data = json.loads(msg)
                    except json.JSONDecodeError:
                        continue

                    fr = data.get("flow_update")
                    if isinstance(fr, dict):
                        tag = int(fr.get("frame_tag") or fr.get("frame_seq") or -1)
                        okng = fr.get("okng") or extract_okng(fr.get("json_results")) or "-"
                        json_results = fr.get("json_results")
                        summary = _build_cli_summary(fr, json_results)
                        self.result.emit(tag, okng, json_results, summary)
                        result_count += 1
                        if self.max_results is not None and result_count >= self.max_results:
                            break

                    pb64 = data.get("preview_frame")
                    ptag = int(data.get("preview_frame_tag", -1))
                    if pb64 and isinstance(pb64, str):
                        try:
                            _, b64data = pb64.split(",", 1)
                            raw = base64.b64decode(b64data)
                            img = QImage.fromData(raw)
                            if not img.isNull():
                                self.preview.emit(img, ptag)
                        except Exception as exc:
                            self.log.emit(f"预览帧解码失败: {exc}")

        try:
            asyncio.run(_loop())
        except Exception as exc:
            self.log.emit(f"WebSocket 异常: {exc}")


def render_annotated(
    image: QImage,
    results: Any,
    okng: str,
    frame_tag: Any,
    result_tag: Any,
    summary: Optional[str] = None,
) -> QPixmap:
    """用 Qt 在图像上绘制 overlay，返回 QPixmap。"""
    pixmap = QPixmap(image.size())
    pixmap.convertFromImage(image)
    painter = QPainter(pixmap)
    try:
        draw_overlay(painter, image, results, okng, frame_tag, result_tag, summary)
    finally:
        painter.end()
    return pixmap


async def _headless_loop(
    ws_url: str,
    token: str,
    duration: Optional[float],
    max_results: Optional[int],
    on_preview,
    on_result,
    on_log,
) -> None:
    """无窗口模式下的 WebSocket 接收协程。"""
    headers: Dict[str, str] = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    async with connect(
        ws_url, extra_headers=headers, open_timeout=5
    ) as ws:
        start = asyncio.get_event_loop().time()
        result_count = 0
        while True:
            QApplication.processEvents()
            if duration is not None:
                elapsed = asyncio.get_event_loop().time() - start
                if elapsed >= duration:
                    break
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=1.0)
            except asyncio.TimeoutError:
                continue

            try:
                data = json.loads(msg)
            except json.JSONDecodeError:
                continue

            fr = data.get("flow_update")
            if isinstance(fr, dict):
                tag = int(fr.get("frame_tag") or fr.get("frame_seq") or -1)
                okng = fr.get("okng") or extract_okng(fr.get("json_results")) or "-"
                json_results = fr.get("json_results")
                summary = _build_cli_summary(fr, json_results)
                on_result(tag, okng, json_results, summary)
                result_count += 1
                if max_results is not None and result_count >= max_results:
                    break

            pb64 = data.get("preview_frame")
            ptag = int(data.get("preview_frame_tag", -1))
            if pb64 and isinstance(pb64, str):
                try:
                    _, b64data = pb64.split(",", 1)
                    raw = base64.b64decode(b64data)
                    img = QImage.fromData(raw)
                    if not img.isNull():
                        on_preview(img, ptag)
                except Exception as exc:
                    on_log(f"预览帧解码失败: {exc}")


def run_headless(
    ws_url: str,
    token: str,
    duration: Optional[float],
    max_results: Optional[int],
    output_path: str,
) -> int:
    """无窗口模式：接收数据、打印摘要、保存最近一帧匹配成功的标注图。"""
    app = QApplication.instance() or QApplication(sys.argv[:1])

    latest_image: Optional[QImage] = None
    latest_tag = -1
    latest_result_tag = -1
    result_map: Dict[int, Tuple[str, Any, str]] = {}
    saved = False

    def on_preview(image: QImage, tag: int) -> None:
        nonlocal latest_image, latest_tag
        latest_image = image
        latest_tag = tag
        _maybe_render_and_save()

    def on_result(tag: int, okng: str, json_results: Any, summary: str) -> None:
        nonlocal saved, latest_result_tag
        result_map[tag] = (okng, json_results, summary)
        latest_result_tag = tag

        print(f"[RESULT] frame_tag={tag} okng={okng}")
        if summary:
            print(summary)
        boxes = extract_boxes(json_results)
        print(f"  共 {len(boxes)} 个目标")
        for box, label in boxes:
            print(f"  {label}: {box}")
        print("-" * 40)

        _maybe_render_and_save()

    def _maybe_render_and_save() -> None:
        nonlocal latest_image, latest_tag, latest_result_tag, saved
        if latest_image is None:
            return
        matched = result_map.get(latest_tag)
        if matched is None:
            return
        result_tag = latest_tag
        okng, json_results, summary = matched
        pixmap = render_annotated(
            latest_image, json_results, okng, latest_tag, result_tag, summary
        )
        if output_path and not saved:
            if pixmap.save(output_path):
                print(f"[SAVE] 已保存标注图: {output_path} (精确匹配 frame_tag={latest_tag})")
                saved = True
            else:
                print(f"[WARN] 保存失败: {output_path}")

    def on_log(msg: str) -> None:
        print(f"[LOG] {msg}")

    session = requests.Session()
    session.cookies.set("access_token", token)
    mjpeg = MjpegThread(http_url_from_ws(ws_url), session)
    mjpeg.frame.connect(on_preview)
    mjpeg.log.connect(on_log)
    mjpeg.start()
    try:
        asyncio.run(
            _headless_loop(
                ws_url, token, duration, max_results, on_preview, on_result, on_log
            )
        )
    finally:
        mjpeg.stop()
        mjpeg.wait()
        session.close()

    if latest_image is None:
        print("[ERROR] 未收到任何预览帧")
        return 1
    if not result_map:
        print("[ERROR] 未收到任何推理结果")
        return 1
    if not saved:
        print("[WARN] 未找到与预览帧 tag 对齐的推理结果，未保存图片")
        return 1
    return 0


class PreviewWindow(QMainWindow):
    """实时显示窗口（--show 模式）。"""

    def __init__(self, output_path: Optional[str] = None) -> None:
        super().__init__()
        self.output_path = output_path
        self.latest_image: Optional[QImage] = None
        self.latest_tag = -1
        self.result_map: Dict[int, Tuple[str, Any, str]] = {}

        self.setWindowTitle("CamOS 实时预览 + 推理结果（CLI）")
        self.resize(1280, 720)
        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)

        self.image_label = QLabel("等待数据...")
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setStyleSheet("background-color: #1a1a1a; color: #888;")
        self.image_label.setSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Expanding
        )
        layout.addWidget(self.image_label)

    def update_preview(self, image: QImage, tag: int) -> None:
        self.latest_image = image
        self.latest_tag = tag
        self._render()

    def update_result(self, tag: int, okng: str, json_results: Any, summary: str) -> None:
        self.result_map[tag] = (okng, json_results, summary)
        if len(self.result_map) > 200:
            oldest = min(self.result_map.keys())
            del self.result_map[oldest]
        if tag == self.latest_tag:
            self._render()

    def _render(self) -> None:
        if self.latest_image is None:
            return
        matched = self.result_map.get(self.latest_tag)
        okng = matched[0] if matched else "-"
        results = matched[1] if matched else None
        summary = matched[2] if matched else None
        result_tag = self.latest_tag if matched else "-"

        pixmap = render_annotated(
            self.latest_image, results, okng, self.latest_tag, result_tag, summary
        )
        self.image_label.setPixmap(
            pixmap.scaled(
                self.image_label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
        )
        if self.output_path and matched:
            pixmap.save(self.output_path)


def run_gui(
    ws_url: str,
    token: str,
    duration: Optional[float],
    max_results: Optional[int],
    output_path: str,
) -> int:
    """带 Qt 窗口的实时显示模式。"""
    app = QApplication(sys.argv[:1])
    win = PreviewWindow(output_path)
    win.show()

    worker = WsWorker(ws_url, token, duration, max_results, parent=win)
    worker.preview.connect(win.update_preview)
    worker.result.connect(win.update_result)
    worker.log.connect(lambda m: print(f"[LOG] {m}"))
    worker.start()
    session = requests.Session()
    session.cookies.set("access_token", token)
    mjpeg = MjpegThread(http_url_from_ws(ws_url), session, win)
    mjpeg.frame.connect(win.update_preview)
    mjpeg.log.connect(lambda message: print(f"[LOG] {message}"))
    mjpeg.start()

    rc = app.exec_()
    worker.stop()
    mjpeg.stop()
    mjpeg.wait()
    session.close()
    return rc


def main() -> int:
    parser = argparse.ArgumentParser(
        description="CamOS 实时预览 + 推理结果可视化（命令行版）"
    )
    parser.add_argument(
        "--url",
        default="ws://192.168.1.100/ws",
        help="CamOS WebSocket 地址（默认: ws://192.168.1.100/ws）",
    )
    parser.add_argument("--username", default=DEFAULT_USERNAME, help="登录用户名")
    parser.add_argument("--password", default=DEFAULT_PASSWORD, help="登录密码")
    parser.add_argument(
        "--duration",
        type=float,
        default=None,
        help="运行时长（秒），默认一直运行直到 Ctrl+C",
    )
    parser.add_argument(
        "--max-results",
        type=int,
        default=None,
        help="收到指定数量结果后退出",
    )
    parser.add_argument(
        "--output",
        "-o",
        default="annotated_preview.jpg",
        help="保存标注图路径（默认: annotated_preview.jpg）",
    )
    parser.add_argument(
        "--show",
        action="store_true",
        help="打开 Qt 窗口实时显示（否则只保存图片并打印结果）",
    )
    args = parser.parse_args()

    http_url = http_url_from_ws(args.url)
    try:
        token = login(http_url, args.username, args.password)
    except Exception as exc:
        print(f"[ERROR] 登录失败: {exc}")
        return 1

    if args.show:
        return run_gui(args.url, token, args.duration, args.max_results, args.output)
    return run_headless(
        args.url, token, args.duration, args.max_results, args.output
    )


if __name__ == "__main__":
    sys.exit(main())
