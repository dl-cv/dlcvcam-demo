# -*- coding: utf-8 -*-
"""CamOS 预览结果解析与 Qt 渲染辅助函数。

被 main.py（GUI demo）和 main_cli.py（命令行 demo）共用。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, List, Optional, Tuple

from qtpy.QtCore import QPoint, Qt
from qtpy.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen


def format_frame_time(timestamp_ns: Optional[int]) -> str:
    if timestamp_ns is None:
        return "-"
    seconds, nanos = divmod(timestamp_ns, 1_000_000_000)
    local_time = datetime.fromtimestamp(seconds).astimezone()
    return f"{local_time:%Y-%m-%d %H:%M:%S}.{nanos // 1_000_000:03d} {local_time:%z}"


def _box_from_item(item: Any) -> Optional[List[int]]:
    """从单条检测结果中解析 bbox [x1, y1, x2, y2]。"""
    if not isinstance(item, dict):
        return None
    for key in ("bbox", "box", "rect"):
        val = item.get(key)
        if isinstance(val, (list, tuple)) and len(val) >= 4:
            return [int(v) for v in val[:4]]
    if all(k in item for k in ("x1", "y1", "x2", "y2")):
        return [int(item[k]) for k in ("x1", "y1", "x2", "y2")]
    if all(k in item for k in ("x", "y", "w", "h")):
        x, y, w, h = [int(item[k]) for k in ("x", "y", "w", "h")]
        return [x, y, x + w, y + h]
    return None


def _label_from_item(item: Any) -> str:
    """从单条检测结果中构造 label，可附带置信度。"""
    if not isinstance(item, dict):
        return ""
    label = (
        item.get("category_name")
        or item.get("label")
        or item.get("class_name")
        or item.get("name")
        or item.get("class")
        or ""
    )
    label = str(label).strip()
    score = item.get("score")
    if score is not None:
        try:
            label = f"{label} {float(score):.3f}" if label else f"{float(score):.3f}"
        except (TypeError, ValueError):
            pass
    return label


def _collect_boxes(json_results: Any) -> List[Tuple[List[int], str]]:
    """递归收集所有检测框（内部辅助，不去重）。"""
    boxes: List[Tuple[List[int], str]] = []
    if isinstance(json_results, list):
        for item in json_results:
            boxes.extend(_collect_boxes(item))
    elif isinstance(json_results, dict):
        # 如果当前 dict 自身就是一条检测结果，直接取框
        box = _box_from_item(json_results)
        if box is not None:
            boxes.append((box, _label_from_item(json_results)))
            return boxes
        # 否则优先在已知键中查找结果数组
        for key in ("results", "detections", "objects", "items"):
            arr = json_results.get(key)
            if isinstance(arr, list):
                for item in arr:
                    boxes.extend(_collect_boxes(item))
                return boxes
        # 没有直接的结果数组，则递归到所有子节点
        for value in json_results.values():
            boxes.extend(_collect_boxes(value))
    return boxes


def extract_boxes(json_results: Any) -> List[Tuple[List[int], str]]:
    """递归地从 json_results 中提取所有检测框，并去除完全重复的框。

    支持两种常见嵌套结构：
    - { "last": { "by_image": [{ "results": [...] }] } }
    - { "by_node": { "<node_id>": { "by_image": [{ "results": [...] }] } } }
    - 以及任意嵌套 dict/list 中的 results / detections / objects / items 数组
    """
    boxes = _collect_boxes(json_results)
    seen: set = set()
    unique: List[Tuple[List[int], str]] = []
    for box, label in boxes:
        key = (tuple(box), label)
        if key not in seen:
            seen.add(key)
            unique.append((box, label))
    return unique


def extract_summary(json_results: Any) -> str:
    """递归查找 result_summary 字段。"""
    if isinstance(json_results, dict):
        summary = json_results.get("result_summary")
        if isinstance(summary, str) and summary.strip():
            return summary
        for value in json_results.values():
            s = extract_summary(value)
            if s:
                return s
    elif isinstance(json_results, list):
        for item in json_results:
            s = extract_summary(item)
            if s:
                return s
    return ""


def extract_okng(json_results: Any) -> Optional[str]:
    """递归查找 okng 字段（优先 last.okng）。"""
    if isinstance(json_results, dict):
        okng = json_results.get("okng")
        if isinstance(okng, str) and okng:
            return okng
        last = json_results.get("last")
        if isinstance(last, dict):
            okng = last.get("okng")
            if isinstance(okng, str) and okng:
                return okng
        for value in json_results.values():
            okng = extract_okng(value)
            if okng:
                return okng
    elif isinstance(json_results, list):
        for item in json_results:
            okng = extract_okng(item)
            if okng:
                return okng
    return None


def _normalize_reason_items(value: Any) -> List[str]:
    """将字符串或字符串序列规范化为非空文本列表。"""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        items = value
    else:
        items = [value]
    result: List[str] = []
    for item in items:
        text = str(item).strip()
        if text and text not in result:
            result.append(text)
    return result


def _collect_reasons(data: Any, out: List[str]) -> None:
    if isinstance(data, dict):
        for text in _normalize_reason_items(data.get("reason")):
            if text not in out:
                out.append(text)
        for key, value in data.items():
            if key != "reason":
                _collect_reasons(value, out)
    elif isinstance(data, list):
        for item in data:
            _collect_reasons(item, out)


def extract_reason(json_results: Any) -> str:
    """提取流程判定原因（优先读取 last.by_image[].reason）。"""
    if json_results is None:
        return ""
    reasons: List[str] = []
    if isinstance(json_results, dict):
        last = json_results.get("last")
        if isinstance(last, dict) and isinstance(last.get("by_image"), list):
            for img_item in last["by_image"]:
                if isinstance(img_item, dict):
                    for text in _normalize_reason_items(img_item.get("reason")):
                        if text not in reasons:
                            reasons.append(text)
            if reasons:
                return "；".join(reasons)
    _collect_reasons(json_results, reasons)
    return "；".join(reasons)


def _draw_text_bg(
    painter: QPainter, x: int, y: int, text: str, color: QColor
) -> None:
    """绘制带半透明黑色背景的文本，保证在任意画面上可读。"""
    fm = QFontMetrics(painter.font())
    rect = fm.boundingRect(text)
    # boundingRect 返回以 baseline 为基准的 QRect；这里做近似偏移
    bg = rect.adjusted(-4, -2, 4, 2)
    bg.moveTopLeft(QPoint(x, y - fm.ascent()))
    painter.fillRect(bg, QColor(0, 0, 0, 180))
    painter.setPen(QPen(color))
    painter.drawText(x, y, text)


def draw_boxes(
    painter: QPainter,
    image: Any,
    boxes: List[Tuple[List[int], str]],
    okng: str,
    font_name: str = "Microsoft YaHei",
    draw_labels: bool = True,
) -> None:
    """按原始图像→显示区域的缩放比例绘制检测框与 label。

    注意：这里不直接硬画原始坐标，而是根据 `painter.device()` 与 `image`
    的尺寸比例进行缩放，保证框始终贴合显示出来的画面。
    """
    if not boxes:
        return

    device = painter.device()
    dw, dh = device.width(), device.height()
    iw, ih = image.width(), image.height()
    sx = dw / max(iw, 1)
    sy = dh / max(ih, 1)

    # OK 绿色，NG 红色
    color = QColor(0, 255, 0) if okng == "OK" else QColor(255, 0, 0)

    for box, label in boxes:
        x1, y1, x2, y2 = box
        rx1 = int(x1 * sx)
        ry1 = int(y1 * sy)
        rw = int((x2 - x1) * sx)
        rh = int((y2 - y1) * sy)

        # 根据显示出来的框面积自适应线宽和字号
        area = max(1, rw * rh)
        scale = 1.0 + (area - 800) / (30000 - 800)
        scale = max(1.0, min(2.0, scale))
        pen_width = max(1, int(2 * scale))
        font_size = max(8, int(11 * scale))

        painter.setPen(QPen(color, pen_width))
        painter.drawRect(rx1, ry1, rw, rh)

        if draw_labels and label:
            painter.setFont(QFont(font_name, font_size, QFont.Bold))
            _draw_text_bg(painter, rx1, max(ry1 - 4, font_size), label, color)


def draw_overlay(
    painter: QPainter,
    image: Any,
    results: Any,
    okng: str,
    frame_tag: Any,
    result_tag: Any,
    summary: Optional[str] = None,
    font_name: str = "Microsoft YaHei",
) -> None:
    """在已设置好的 QPainter 上绘制结果 overlay。

    - image 仅用于计算缩放比例；实际绘制区域为 painter.device() 大小。
    - 绘制 header、result_summary 文本、检测框与 label。
    """
    device = painter.device()
    dw, dh = device.width(), device.height()
    iw, ih = image.width(), image.height()
    sx = dw / max(iw, 1)
    sy = dh / max(ih, 1)

    color = QColor(0, 255, 0) if okng == "OK" else QColor(255, 0, 0)
    painter.setPen(QPen(color, 2))
    painter.setFont(QFont(font_name, 12, QFont.Bold))

    header = f"frame_tag: {frame_tag}  result_tag: {result_tag}  {okng}"
    _draw_text_bg(painter, 10, 24, header, color)

    boxes = extract_boxes(results)
    for box, label in boxes:
        x1, y1, x2, y2 = box
        rx1 = int(x1 * sx)
        ry1 = int(y1 * sy)
        rw = int((x2 - x1) * sx)
        rh = int((y2 - y1) * sy)
        painter.setPen(QPen(color, 2))
        painter.drawRect(rx1, ry1, rw, rh)
        if label:
            painter.setFont(QFont(font_name, 10, QFont.Bold))
            _draw_text_bg(painter, rx1, max(ry1 - 4, 14), label, color)

    if summary:
        painter.setFont(QFont(font_name, 12, QFont.Bold))
        lines = summary.splitlines()
        line_h = QFontMetrics(painter.font()).height()
        y = dh - 10 - line_h * (len(lines) - 1)
        for line in lines:
            _draw_text_bg(painter, 10, y, line, color)
            y += line_h
