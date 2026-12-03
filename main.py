# -*- coding: utf-8 -*-
"""CamOS Demo — 实时预览 + 推理结果帧级对齐 Demo（qtpy + PySide6）。

当前 demo 能力：
- 扫描局域网内 GigE Vision 智能相机（GVCP DISCOVERY）。
- 选择/手动输入相机地址并连接；连接时使用默认账号自动登录，失败才提示。
- 预览实时画面（MJPEG / WebSocket）。
- 推理结果可视化，并按 frame_tag 与画面帧级对齐。
- 右侧结果面板实时显示 OK/NG、结果详情、运行日志。

对齐规则：
- 图像每帧携带 frame_tag（来自 MJPEG 的 X-Frame-Tag 或 WS 的 preview_frame_tag）。
- 推理结果携带同一 frame_tag（来自 WS 的 flow_update.frame_tag）。
- 若当前帧有精确匹配的结果则使用精确匹配；否则使用最新收到的结果，保证画面始终有 overlay。
"""

from __future__ import annotations

import asyncio
import base64
import json
import sys
from datetime import datetime
from typing import Any, List, Optional, Tuple

DEFAULT_USERNAME = "admin"
DEFAULT_PASSWORD = "dlcv2026"

import requests
from websockets.legacy.client import connect

from gvcp_discovery import DiscoveryDevice, GvcpDiscoveryClient
from preview_utils import format_frame_time, draw_boxes, extract_boxes, extract_okng, extract_reason, extract_summary

from qtpy.QtCore import Qt, QSettings, QThread, QTimer, Signal
from qtpy.QtGui import QFontMetrics, QImage, QPainter, QPixmap
from qtpy.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)


# ---------------------------------------------------------------------------
# GigE Vision 发现线程
# ---------------------------------------------------------------------------
class DiscoveryThread(QThread):
    finished = Signal(list)  # List[DiscoveryDevice]
    log = Signal(str)

    def __init__(self, timeout: float = 2.0, parent: Optional[Any] = None) -> None:
        super().__init__(parent)
        self.timeout = timeout

    def run(self) -> None:
        self.log.emit("开始扫描 GigE Vision 相机...")
        try:
            devices = GvcpDiscoveryClient().discover(timeout=self.timeout)
            self.log.emit(f"扫描完成，发现 {len(devices)} 台相机")
            self.finished.emit(devices)
        except Exception as exc:
            self.log.emit(f"扫描失败: {exc}")
            self.finished.emit([])


# ---------------------------------------------------------------------------
# MJPEG 拉流线程
# ---------------------------------------------------------------------------
class MjpegThread(QThread):
    frame = Signal(QImage, int, object)  # 图像、帧号、Unix 纳秒时间
    log = Signal(str)

    def __init__(
        self,
        base_url: str,
        session: requests.Session,
        parent: Optional[Any] = None,
    ) -> None:
        super().__init__(parent)
        self.base_url = base_url.rstrip("/")
        self.session = session
        self._stop = False
        self._first = True

    def stop(self) -> None:
        self._stop = True
        self.wait(2000)

    def run(self) -> None:
        url = f"{self.base_url}/preview/stream"
        self.log.emit(f"MJPEG 拉流启动: {url}")
        try:
            with self.session.get(url, stream=True, timeout=10) as resp:
                resp.raise_for_status()
                boundary = b"--frame"
                buf = b""
                for chunk in resp.iter_content(chunk_size=8192):
                    if self._stop:
                        break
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
                        for line in headers.splitlines():
                            key, _, value = line.partition(":")
                            k = key.strip().lower()
                            v = value.strip()
                            if k == "content-length":
                                try:
                                    content_length = int(v)
                                except ValueError:
                                    pass
                            elif k == "x-frame-timestamp-ns":
                                try:
                                    timestamp_ns = int(v)
                                except ValueError:
                                    pass
                            elif k == "x-frame-tag":
                                try:
                                    frame_tag = int(v)
                                except ValueError:
                                    pass

                        if content_length is not None:
                            body = body[:content_length]
                        if not body:
                            continue

                        image = QImage.fromData(body)
                        if not image.isNull():
                            if self._first:
                                self.log.emit(f"收到第一帧 MJPEG，tag={frame_tag}")
                                self._first = False
                            self.frame.emit(image, frame_tag, timestamp_ns)
        except Exception as exc:
            self.log.emit(f"MJPEG 流异常: {exc}")


# ---------------------------------------------------------------------------
# WebSocket 结果线程
# ---------------------------------------------------------------------------
class WsThread(QThread):
    result = Signal(int, str, object, object)  # 帧号、判定、结果、Unix 纳秒时间
    preview = Signal(QImage, int)  # image, preview_frame_tag
    log = Signal(str)

    def __init__(
        self,
        base_url: str,
        access_token: Optional[str] = None,
        parent: Optional[Any] = None,
    ) -> None:
        super().__init__(parent)
        self.ws_url = base_url.replace("http", "ws").rstrip("/") + "/ws"
        self.access_token = access_token
        self._stop = False
        self._first_result = True
        self._first_preview = True

    def stop(self) -> None:
        self._stop = True
        self.wait(2000)

    def run(self) -> None:
        async def _loop() -> None:
            try:
                extra_headers: dict[str, str] = {}
                if self.access_token:
                    extra_headers["Authorization"] = f"Bearer {self.access_token}"
                self.log.emit(f"WebSocket 连接: {self.ws_url}")
                async with connect(
                    self.ws_url, open_timeout=5, extra_headers=extra_headers
                ) as ws:
                    self.log.emit("WebSocket 已连接")
                    while not self._stop:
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
                            json_results = fr.get("json_results")
                            okng = fr.get("okng") or extract_okng(json_results)
                            if not okng:
                                okng = "OK" if fr.get("ok") else "NG"
                            if self._first_result:
                                self.log.emit(f"收到第一个推理结果，tag={tag}, okng={okng}")
                                self._first_result = False
                            timestamp_ns = None
                            try:
                                timestamp_ns = int(fr.get("frame_timestamp_ns"))
                            except (ValueError, TypeError):
                                pass
                            self.result.emit(tag, okng, json_results, timestamp_ns)

                        pb64 = data.get("preview_frame")
                        ptag = int(data.get("preview_frame_tag", -1))
                        if pb64 and isinstance(pb64, str):
                            try:
                                _, b64data = pb64.split(",", 1)
                                raw = base64.b64decode(b64data)
                                img = QImage.fromData(raw)
                                if not img.isNull():
                                    if self._first_preview:
                                        self.log.emit(f"收到第一张 WS 预览图，tag={ptag}")
                                        self._first_preview = False
                                    self.preview.emit(img, ptag)
                            except Exception as exc:
                                self.log.emit(f"WS 预览帧解码失败: {exc}")
            except Exception as exc:
                self.log.emit(f"WebSocket 异常: {exc}")

        asyncio.run(_loop())


# ---------------------------------------------------------------------------
# 主窗口
# ---------------------------------------------------------------------------
class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("智能相机上位机 Demo")
        screen = QApplication.primaryScreen()
        if screen is not None:
            sg = screen.availableGeometry()
            win_w = min(int(sg.width() * 0.95), 1920)
            win_h = min(int(sg.height() * 0.95), 1080)
        else:
            win_w, win_h = 1920, 1080
        self.resize(win_w, win_h)
        self.setMinimumSize(1440, 900)

        self._mjpeg_thread: Optional[MjpegThread] = None
        self._ws_thread: Optional[WsThread] = None
        self._discovery_thread: Optional[DiscoveryThread] = None
        self._session: Optional[requests.Session] = None
        self._devices: List[DiscoveryDevice] = []

        self._current_frame_tag: Any = "-"
        self._current_result_tag: Any = "-"
        self.frame_timestamp_ns: Optional[int] = None
        self.result_timestamp_ns: Optional[int] = None
        self._current_okng = "-"
        self._current_results: Any = None
        self._current_frame_image: Optional[QImage] = None
        self._latest_result_tag: int = -1
        self._result_map: dict[int, Tuple[str, Any, str, Optional[int]]] = {}

        self._build_ui()

        # 记住上次相机地址
        self.settings = QSettings("CamOS", "Demo")
        last_url = self.settings.value("last_camera_url", "http://192.168.1.100")
        self.url_edit.setText(str(last_url))

        # 启动后自动扫描一次
        QTimer.singleShot(0, self._on_scan)

    # -----------------------------------------------------------------------
    # UI 构建
    # -----------------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        # 顶部工具栏
        top = QHBoxLayout()

        self.scan_btn = QPushButton("扫描相机")
        self.scan_btn.setToolTip("通过 GigE Vision 发现协议扫描局域网内智能相机")
        self.scan_btn.clicked.connect(self._on_scan)
        top.addWidget(self.scan_btn)

        top.addWidget(QLabel("已发现相机:"))
        self.device_combo = QComboBox()
        combo_fm = QFontMetrics(self.device_combo.font())
        combo_min_w = combo_fm.horizontalAdvance("未知用户  192.168.1.100  (无序列号)") + 40
        self.device_combo.setMinimumWidth(max(combo_min_w, 280))
        self.device_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.device_combo.setPlaceholderText("请先扫描相机")
        self.device_combo.currentIndexChanged.connect(self._on_device_selected)
        top.addWidget(self.device_combo, stretch=1)

        top.addStretch()
        top.addWidget(QLabel("CamOS 地址:"))
        self.url_edit = QLineEdit("http://192.168.1.100")
        url_fm = QFontMetrics(self.url_edit.font())
        url_min_w = url_fm.horizontalAdvance(self.url_edit.text()) + 40
        self.url_edit.setMinimumWidth(max(url_min_w, 200))
        top.addWidget(self.url_edit)

        self.connect_btn = QPushButton("连接")
        self.connect_btn.setCheckable(True)
        self.connect_btn.clicked.connect(self._toggle_connect)
        top.addWidget(self.connect_btn)
        layout.addLayout(top)

        # 主体：左侧画面 + 右侧结果面板
        splitter = QSplitter(Qt.Horizontal)

        # 左侧画面
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.image_label = QLabel("未连接")
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setStyleSheet("background-color: #1a1a1a; color: #888;")
        self.image_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.image_label.setMinimumSize(640, 480)
        left_layout.addWidget(self.image_label)
        splitter.addWidget(left_widget)

        # 右侧面板
        right_widget = QWidget()
        right_widget.setMinimumWidth(360)
        right_widget.setMaximumWidth(520)
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(8, 8, 8, 8)
        right_layout.setSpacing(10)

        title = QLabel("智能相机上位机 Demo")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 18px; font-weight: bold; color: #333;")
        right_layout.addWidget(title)

        # OK/NG 大指示灯
        self.okng_label = QLabel("-")
        self.okng_label.setAlignment(Qt.AlignCenter)
        self.okng_label.setFrameStyle(QFrame.StyledPanel | QFrame.Sunken)
        self.okng_label.setMinimumHeight(80)
        self._set_okng_style("-")
        right_layout.addWidget(self.okng_label)

        # 帧信息
        self.info_label = QLabel(
            "frame_tag: -\nresult_tag: -\n目标数: -\n缓存结果: 0"
        )
        self.info_label.setStyleSheet("color: #444; line-height: 1.4;")
        right_layout.addWidget(self.info_label)

        # 结果详情
        right_layout.addWidget(QLabel("结果详情:"))
        self.detail_edit = QPlainTextEdit()
        self.detail_edit.setReadOnly(True)
        self.detail_edit.setPlaceholderText("等待推理结果...")
        self.detail_edit.setMaximumBlockCount(200)
        self.detail_edit.setStyleSheet("font-family: Microsoft YaHei, Consolas; font-size: 13px;")
        right_layout.addWidget(self.detail_edit, stretch=1)

        # 日志
        right_layout.addWidget(QLabel("运行日志:"))
        self.log_edit = QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        self.log_edit.setMaximumBlockCount(300)
        self.log_edit.setStyleSheet("font-family: Consolas, monospace; font-size: 14px;")
        right_layout.addWidget(self.log_edit, stretch=1)

        splitter.addWidget(right_widget)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([self.width() - 420, 420])
        layout.addWidget(splitter, stretch=1)

        # 底部状态栏
        self.status_label = QLabel("frame_tag: - | result_tag: - | OK/NG: - | 缓存: 0")
        layout.addWidget(self.status_label)

    def _set_okng_style(self, okng: str) -> None:
        if okng == "OK":
            bg, fg = "#28a745", "#ffffff"
        elif okng == "NG":
            bg, fg = "#dc3545", "#ffffff"
        else:
            bg, fg = "#6c757d", "#ffffff"
        self.okng_label.setStyleSheet(
            f"QLabel {{ background-color: {bg}; color: {fg}; "
            f"font-size: 36px; font-weight: bold; "
            f"border-radius: 10px; padding: 10px; }}"
        )

    # -----------------------------------------------------------------------
    # 扫描与选择
    # -----------------------------------------------------------------------
    def _on_scan(self) -> None:
        if self._discovery_thread is not None and self._discovery_thread.isRunning():
            self._log("扫描已在进行中")
            return
        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("扫描中...")
        self.device_combo.clear()
        self.device_combo.setPlaceholderText("正在扫描...")
        self._devices = []
        self._discovery_thread = DiscoveryThread(timeout=2.0, parent=self)
        self._discovery_thread.finished.connect(self._on_scan_finished)
        self._discovery_thread.log.connect(self._log)
        self._discovery_thread.start()

    def _on_scan_finished(self, devices: List[DiscoveryDevice]) -> None:
        # 只保留型号包含 DLCV 的相机
        total = len(devices)
        devices = [d for d in devices if "DLCV" in (d.model or "").upper()]
        filtered = total - len(devices)

        # 按用户名排序，空名称排最后
        devices = sorted(
            devices,
            key=lambda d: (d.user_name or "").lower() or "\uffff",
        )
        self._devices = devices
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText("扫描相机")
        self.device_combo.clear()

        if filtered:
            self._log(f"扫描发现 {total} 台相机，已过滤掉 {filtered} 台非 DLCV 型号")

        if not devices:
            self.device_combo.setPlaceholderText("未发现 DLCV 相机")
            self._log("未发现型号包含 DLCV 的智能相机")
            return

        for dev in devices:
            display = f"{dev.user_name or '未知用户'}  {dev.ip}  ({dev.serial or '无序列号'})"
            self.device_combo.addItem(display, dev.ip)

        self.device_combo.setCurrentIndex(0)
        self._sync_url_from_selection()
        self._log(f"发现 {len(devices)} 台相机，已选择第一台 {self.device_combo.currentData()}")
        self._discovery_thread = None

    def _on_device_selected(self) -> None:
        self._sync_url_from_selection()

    def _sync_url_from_selection(self) -> None:
        ip = self.device_combo.currentData()
        if ip:
            self.url_edit.setText(f"http://{ip}")

    # -----------------------------------------------------------------------
    # 连接/断开
    # -----------------------------------------------------------------------
    def _toggle_connect(self) -> None:
        if self.connect_btn.isChecked():
            base_url = self.url_edit.text().strip()
            if not base_url:
                QMessageBox.warning(self, "提示", "请输入 CamOS 地址")
                self.connect_btn.setChecked(False)
                return

            self.settings.setValue("last_camera_url", base_url)
            self._log(f"准备连接: {base_url}")
            session = self._try_login(base_url)
            if session is None:
                self.connect_btn.setChecked(False)
                return

            self._session = session
            self._start(base_url, session)
            self.connect_btn.setText("断开")
        else:
            self._log("断开连接")
            self._stop()
            self.connect_btn.setText("连接")

    def _try_login(self, base_url: str) -> Optional[requests.Session]:
        session = requests.Session()
        try:
            resp = session.post(
                f"{base_url.rstrip('/')}/api/auth/login",
                json={"username": DEFAULT_USERNAME, "password": DEFAULT_PASSWORD},
                timeout=5,
            )
            resp.raise_for_status()
            self._log("登录成功")
            return session
        except requests.HTTPError as exc:
            detail = ""
            if exc.response is not None:
                try:
                    detail = exc.response.json().get("detail", "")
                except Exception:
                    detail = exc.response.text
            self._log(f"登录失败: {detail or exc}")
            QMessageBox.warning(
                self,
                "登录失败",
                f"默认账号 {DEFAULT_USERNAME} 自动登录失败：{detail or exc}",
            )
        except requests.RequestException as exc:
            self._log(f"无法连接登录接口: {exc}")
            QMessageBox.warning(self, "登录失败", f"无法连接 CamOS 登录接口：{exc}")
        return None

    def _start(self, base_url: str, session: requests.Session) -> None:
        self._stop()
        self._result_map.clear()
        self._latest_result_tag = -1
        self._current_frame_tag = "-"
        self._current_result_tag = "-"
        self._current_okng = "-"
        self._current_results = None
        self._current_frame_image = None
        self.frame_timestamp_ns = None
        self.result_timestamp_ns = None

        access_token = session.cookies.get("access_token")
        self._log("启动 MJPEG 与 WebSocket 线程")

        self._mjpeg_thread = MjpegThread(base_url, session, self)
        self._mjpeg_thread.frame.connect(self._on_frame)
        self._mjpeg_thread.log.connect(self._log)
        self._mjpeg_thread.start()

        self._ws_thread = WsThread(base_url, access_token, self)
        self._ws_thread.result.connect(self._on_result)
        self._ws_thread.preview.connect(self._on_ws_preview)
        self._ws_thread.log.connect(self._log)
        self._ws_thread.start()

    def _stop(self) -> None:
        if self._mjpeg_thread is not None:
            self._mjpeg_thread.stop()
            self._mjpeg_thread = None
        if self._ws_thread is not None:
            self._ws_thread.stop()
            self._ws_thread = None
        self._current_frame_image = None
        self.image_label.setText("已断开")

    # -----------------------------------------------------------------------
    # 图像/结果处理
    # -----------------------------------------------------------------------
    def _pick_current_result(self, frame_tag: int) -> Tuple[bool, bool]:
        """为当前画面挑选结果。

        返回 (是否有结果, 是否精确匹配)。
        """
        if frame_tag in self._result_map:
            self._current_okng, self._current_results, _, self.result_timestamp_ns = self._result_map[frame_tag]
            self._current_result_tag = frame_tag
            return True, True
        if self._latest_result_tag in self._result_map:
            self._current_okng, self._current_results, _, self.result_timestamp_ns = self._result_map[
                self._latest_result_tag
            ]
            self._current_result_tag = self._latest_result_tag
            return True, False
        self._current_okng = "-"
        self._current_results = None
        self._current_result_tag = "-"
        self.result_timestamp_ns = None
        return False, False

    def _on_frame(self, image: QImage, frame_tag: int, timestamp_ns: Optional[int] = None) -> None:
        self._current_frame_tag = frame_tag
        self.frame_timestamp_ns = timestamp_ns
        self._current_frame_image = image
        has_result, exact = self._pick_current_result(frame_tag)

        pixmap = self._render(image)
        self.image_label.setPixmap(pixmap)
        self._update_status()
        self._update_side_panel()

        boxes = extract_boxes(self._current_results)
        match_info = "精确匹配" if exact else ("最新结果" if has_result else "无结果")
        self._log(
            f"[帧] tag={frame_tag}, 结果={match_info}"
            f"(result_tag={self._current_result_tag}), 目标数={len(boxes)}"
        )

    def _on_ws_preview(self, image: QImage, frame_tag: int) -> None:
        if self._mjpeg_thread is not None and self._mjpeg_thread.isRunning():
            return
        self.frame_timestamp_ns = None
        self._current_frame_tag = frame_tag
        self._current_frame_image = image
        has_result, exact = self._pick_current_result(frame_tag)

        pixmap = self._render(image)
        self.image_label.setPixmap(pixmap)
        self._update_status()
        self._update_side_panel()

        boxes = extract_boxes(self._current_results)
        match_info = "精确匹配" if exact else ("最新结果" if has_result else "无结果")
        self._log(
            f"[WS预览] tag={frame_tag}, 结果={match_info}"
            f"(result_tag={self._current_result_tag}), 目标数={len(boxes)}"
        )

    def _on_result(self, frame_tag: int, okng: str, json_results: Any, timestamp_ns: Optional[int] = None) -> None:
        summary = extract_summary(json_results)
        reason = extract_reason(json_results)
        self._result_map[frame_tag] = (okng, json_results, summary, timestamp_ns)
        self._latest_result_tag = frame_tag

        if len(self._result_map) > 200:
            oldest = min(self._result_map.keys())
            del self._result_map[oldest]

        boxes = extract_boxes(json_results)
        reason_part = f", 原因: {reason}" if reason else ""
        self._log(
            f"[结果] tag={frame_tag}, okng={okng}{reason_part}, 目标数={len(boxes)}, "
            f"摘要: {summary.replace(chr(10), ' | ')}"
        )

        # 如果新结果正好对应当前显示帧，立即刷新
        if frame_tag == self._current_frame_tag:
            self._current_okng, self._current_results, _, self.result_timestamp_ns = self._result_map[frame_tag]
            self._current_result_tag = frame_tag
            self._update_status()
            self._update_side_panel()
            if self._current_frame_image is not None:
                # 基于原始帧重绘，已显示画面上的旧框不能参与叠加
                self.image_label.setPixmap(self._render(self._current_frame_image))

    def _render(self, image: QImage) -> QPixmap:
        display_w = max(self.image_label.width(), 320)
        display_h = max(self.image_label.height(), 240)
        scaled = image.scaled(
            display_w, display_h, Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        pixmap = QPixmap(scaled.size())
        pixmap.convertFromImage(scaled)

        # 在画面上按缩放比例绘制检测框
        boxes = extract_boxes(self._current_results)
        if boxes:
            painter = QPainter(pixmap)
            try:
                draw_boxes(
                    painter,
                    image,
                    boxes,
                    self._current_okng,
                    draw_labels=True,
                )
            finally:
                painter.end()
        return pixmap

    def _update_status(self) -> None:
        boxes = extract_boxes(self._current_results)
        self.status_label.setText(
            f"frame_tag: {self._current_frame_tag} | "
            f"result_tag: {self._current_result_tag} | "
            f"OK/NG: {self._current_okng} | "
            f"目标数: {len(boxes)} | 缓存: {len(self._result_map)}"
        )

    def _update_side_panel(self) -> None:
        self.okng_label.setText(self._current_okng)
        self._set_okng_style(self._current_okng)

        boxes = extract_boxes(self._current_results)
        self.info_label.setText(
            f"frame_tag: {self._current_frame_tag}\n"
            f"帧时间: {format_frame_time(self.frame_timestamp_ns)}\n"
            f"timestamp_ns: {self.frame_timestamp_ns if self.frame_timestamp_ns is not None else '-'}\n"
            f"result_tag: {self._current_result_tag}\n"
            f"结果帧时间: {format_frame_time(self.result_timestamp_ns)}\n"
            f"frame_timestamp_ns: {self.result_timestamp_ns if self.result_timestamp_ns is not None else '-'}\n"
            f"目标数: {len(boxes)}\n"
            f"缓存结果: {len(self._result_map)}"
        )

        detail_lines: List[str] = []
        detail_lines.append(f"整体判定: {self._current_okng}")
        reason = (
            extract_reason(self._current_results)
            if self._current_results is not None
            else ""
        )
        if reason:
            detail_lines.append(f"判定原因: {reason}")
        detail_lines.append("")

        summary = (
            extract_summary(self._current_results)
            if self._current_results is not None
            else ""
        )
        if summary:
            detail_lines.append(summary)
        self.detail_edit.setPlainText("\n".join(detail_lines))

    def _log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        line = f"[{ts}] {msg}"
        print(line)
        self.status_label.setText(msg)
        self.log_edit.appendPlainText(line)

    def closeEvent(self, event) -> None:
        self._stop()
        if self._discovery_thread is not None and self._discovery_thread.isRunning():
            self._discovery_thread.wait(1000)
        event.accept()


def main() -> int:
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
