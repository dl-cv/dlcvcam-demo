# -*- coding: utf-8 -*-
"""CamOS Demo（基于 dlcvcam API）。

功能：本地发现相机、登录、MJPEG 预览、WebSocket 结果订阅、OK/NG 可视化。
"""

from __future__ import annotations

import sys
from datetime import datetime
from typing import Any, List, Optional, Tuple

import requests

from dlcvcam import DlcvCamClient, DeviceInfo
from dlcvcam.results import extract_boxes, extract_okng, extract_reason, extract_summary
from preview_utils import format_frame_time, draw_boxes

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

DEFAULT_USERNAME = "admin"
DEFAULT_PASSWORD = "dlcv2026"


# 发现线程
class DiscoveryThread(QThread):
    """在后台执行 GigE Vision 本地发现。"""

    finished = Signal(list)  # List[DeviceInfo]
    log = Signal(str)

    def __init__(self, client: DlcvCamClient, timeout: float = 2.0) -> None:
        super().__init__()
        self.client = client
        self.timeout = timeout

    def run(self) -> None:
        self.log.emit("开始扫描 GigE Vision 相机...")
        try:
            devices = self.client.discovery.discover_local(timeout=self.timeout)
            self.log.emit(f"扫描完成，发现 {len(devices)} 台 DLCV 相机")
            self.finished.emit(devices)
        except Exception as exc:
            self.log.emit(f"扫描失败: {exc}")
            self.finished.emit([])


# MJPEG 线程
class MjpegThread(QThread):
    """使用 dlcvcam.preview.stream_frames() 拉取 MJPEG 流。"""

    frame = Signal(QImage, int, object)  # 图像、帧号、Unix 纳秒时间
    log = Signal(str)

    def __init__(self, client: DlcvCamClient, parent: Optional[Any] = None) -> None:
        super().__init__(parent)
        self.client = client
        self._stop = False
        self._first = True

    def stop(self) -> None:
        self._stop = True
        self.wait(2000)

    def run(self) -> None:
        self.log.emit("MJPEG 拉流启动")
        try:
            for frame in self.client.preview.stream_frames():
                if self._stop:
                    break
                image = QImage.fromData(frame.data)
                if image.isNull():
                    continue
                if self._first:
                    self.log.emit(f"收到第一帧 MJPEG，tag={frame.frame_tag}")
                    self._first = False
                self.frame.emit(image, frame.frame_tag, frame.timestamp_ns)
        except Exception as exc:
            self.log.emit(f"MJPEG 流异常: {exc}")


# WebSocket 线程
class WsThread(QThread):
    """通过 dlcvcam.WsClient 订阅推理结果与 base64 预览图。"""

    result = Signal(int, str, object, object)  # 帧号、判定、结果、Unix 纳秒时间
    preview = Signal(QImage, int)  # image, preview_frame_tag
    log = Signal(str)

    def __init__(self, client: DlcvCamClient, parent: Optional[Any] = None) -> None:
        super().__init__(parent)
        self.client = client
        self._stop = False
        self._first_result = True
        self._first_preview = True

    def stop(self) -> None:
        self._stop = True
        self.wait(2000)

    def _on_frame(self, frame) -> None:
        """WsClient 同步回调：解析 flow_update 和 preview_frame。"""
        flow = frame.flow_update
        if flow is not None:
            tag = flow.frame_tag
            json_results = flow.json_results
            okng = flow.okng
            if self._first_result:
                self.log.emit(f"收到第一个推理结果，tag={tag}, okng={okng}")
                self._first_result = False
            self.result.emit(tag, okng, json_results, flow.frame_timestamp_ns)

        pf = frame.preview_frame
        if pf is not None:
            img = QImage.fromData(pf.data)
            if not img.isNull():
                if self._first_preview:
                    self.log.emit(f"收到第一张 WS 预览图，tag={pf.frame_tag}")
                    self._first_preview = False
                self.preview.emit(img, pf.frame_tag)

    def run(self) -> None:
        from dlcvcam import WsClient

        ws_client = WsClient(self.client.base_url, self.client.access_token)
        self.log.emit(f"WebSocket 连接: {ws_client.ws_url}")

        class _StopEvent:
            def is_set(_self) -> bool:
                return self._stop

        try:
            ws_client.listen_sync(
                on_frame=self._on_frame,
                on_error=lambda exc: self.log.emit(f"WebSocket 异常: {exc}"),
                stop_event=_StopEvent(),
            )
        except Exception as exc:
            self.log.emit(f"WebSocket 线程结束: {exc}")


# 主窗口
class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("CamOS Demo — dlcvcam API")
        screen = QApplication.primaryScreen()
        if screen is not None:
            sg = screen.availableGeometry()
            win_w = min(int(sg.width() * 0.95), 1920)
            win_h = min(int(sg.height() * 0.95), 1080)
        else:
            win_w, win_h = 1920, 1080
        self.resize(win_w, win_h)
        self.setMinimumSize(1440, 900)

        self.client: Optional[DlcvCamClient] = None
        self._mjpeg_thread: Optional[MjpegThread] = None
        self._ws_thread: Optional[WsThread] = None
        self._discovery_thread: Optional[DiscoveryThread] = None
        self._devices: List[DeviceInfo] = []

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

        self.settings = QSettings("CamOS", "DlcvCamDemo")
        last_url = self.settings.value("last_camera_url", "http://192.168.1.100")
        self.url_edit.setText(str(last_url))

        # 使用一个占位客户端用于本地发现（发现不需要登录）
        self._discovery_client = DlcvCamClient("http://127.0.0.1")
        QTimer.singleShot(0, self._on_scan)

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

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

        splitter = QSplitter(Qt.Horizontal)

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

        right_widget = QWidget()
        right_widget.setMinimumWidth(360)
        right_widget.setMaximumWidth(520)
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(8, 8, 8, 8)
        right_layout.setSpacing(10)

        title = QLabel("CamOS Demo\ndlcvcam API")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 18px; font-weight: bold; color: #333;")
        right_layout.addWidget(title)

        self.okng_label = QLabel("-")
        self.okng_label.setAlignment(Qt.AlignCenter)
        self.okng_label.setFrameStyle(QFrame.StyledPanel | QFrame.Sunken)
        self.okng_label.setMinimumHeight(80)
        self._set_okng_style("-")
        right_layout.addWidget(self.okng_label)

        self.info_label = QLabel(
            "frame_tag: -\nresult_tag: -\n目标数: -\n缓存结果: 0"
        )
        self.info_label.setStyleSheet("color: #444; line-height: 1.4;")
        right_layout.addWidget(self.info_label)

        right_layout.addWidget(QLabel("结果详情:"))
        self.detail_edit = QPlainTextEdit()
        self.detail_edit.setReadOnly(True)
        self.detail_edit.setPlaceholderText("等待推理结果...")
        self.detail_edit.setMaximumBlockCount(200)
        self.detail_edit.setStyleSheet("font-family: Microsoft YaHei, Consolas; font-size: 13px;")
        right_layout.addWidget(self.detail_edit, stretch=1)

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

    def _on_scan(self) -> None:
        if self._discovery_thread is not None and self._discovery_thread.isRunning():
            self._log("扫描已在进行中")
            return
        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("扫描中...")
        self.device_combo.clear()
        self.device_combo.setPlaceholderText("正在扫描...")
        self._devices = []
        self._discovery_thread = DiscoveryThread(self._discovery_client, timeout=2.0)
        self._discovery_thread.finished.connect(self._on_scan_finished)
        self._discovery_thread.log.connect(self._log)
        self._discovery_thread.start()

    def _on_scan_finished(self, devices: List[DeviceInfo]) -> None:
        devices = sorted(devices, key=lambda d: (d.user_name or "").lower() or "\uffff")
        self._devices = devices
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText("扫描相机")
        self.device_combo.clear()

        if not devices:
            self.device_combo.setPlaceholderText("未发现 DLCV 相机")
            self._log("未发现 DLCV 相机")
            return

        for dev in devices:
            self.device_combo.addItem(dev.display_name, dev.ip)

        self.device_combo.setCurrentIndex(0)
        self._sync_url_from_selection()
        self._log(f"发现 {len(devices)} 台相机，已选择 {self.device_combo.currentData()}")
        self._discovery_thread = None

    def _on_device_selected(self) -> None:
        self._sync_url_from_selection()

    def _sync_url_from_selection(self) -> None:
        ip = self.device_combo.currentData()
        if ip:
            self.url_edit.setText(f"http://{ip}")

    def _toggle_connect(self) -> None:
        if self.connect_btn.isChecked():
            base_url = self.url_edit.text().strip()
            if not base_url:
                QMessageBox.warning(self, "提示", "请输入 CamOS 地址")
                self.connect_btn.setChecked(False)
                return

            self.settings.setValue("last_camera_url", base_url)
            self.client = DlcvCamClient(base_url)
            self._log(f"准备连接: {base_url}")
            try:
                self.client.auth.login(DEFAULT_USERNAME, DEFAULT_PASSWORD)
                self._log("登录成功")
            except requests.HTTPError as exc:
                detail = ""
                if exc.response is not None:
                    try:
                        detail = exc.response.json().get("detail", "")
                    except Exception:
                        detail = exc.response.text
                self._log(f"登录失败: {detail or exc}")
                QMessageBox.warning(self, "登录失败", f"默认账号自动登录失败：{detail or exc}")
                self.client = None
                self.connect_btn.setChecked(False)
                return
            except requests.RequestException as exc:
                self._log(f"无法连接登录接口: {exc}")
                QMessageBox.warning(self, "登录失败", f"无法连接 CamOS 登录接口：{exc}")
                self.client = None
                self.connect_btn.setChecked(False)
                return

            self._start()
            self.connect_btn.setText("断开")
        else:
            self._log("断开连接")
            self._stop()
            self.client = None
            self.connect_btn.setText("连接")

    def _start(self) -> None:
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

        if self.client is None:
            return

        self._log("启动 MJPEG 与 WebSocket 线程")

        self._mjpeg_thread = MjpegThread(self.client, self)
        self._mjpeg_thread.frame.connect(self._on_frame)
        self._mjpeg_thread.log.connect(self._log)
        self._mjpeg_thread.start()

        self._ws_thread = WsThread(self.client, self)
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

    def _pick_current_result(self, frame_tag: int) -> Tuple[bool, bool]:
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
        self._log(f"[帧] tag={frame_tag}, 结果={match_info}, 目标数={len(boxes)}")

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
        self._log(f"[WS预览] tag={frame_tag}, 结果={match_info}, 目标数={len(boxes)}")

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
        self._log(f"[结果] tag={frame_tag}, okng={okng}{reason_part}, 目标数={len(boxes)}")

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
        scaled = image.scaled(display_w, display_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        pixmap = QPixmap(scaled.size())
        pixmap.convertFromImage(scaled)

        boxes = extract_boxes(self._current_results)
        if boxes:
            painter = QPainter(pixmap)
            try:
                draw_boxes(painter, image, boxes, self._current_okng, draw_labels=True)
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
        reason = extract_reason(self._current_results) if self._current_results is not None else ""
        if reason:
            detail_lines.append(f"判定原因: {reason}")
        detail_lines.append("")
        summary = extract_summary(self._current_results) if self._current_results is not None else ""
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
