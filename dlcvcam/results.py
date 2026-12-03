# -*- coding: utf-8 -*-
"""推理结果解析工具。

提供与旧 ``preview_utils.py`` 对齐的辅助函数，方便 demo 复用绘制逻辑。
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from .models import CaptureResult, DetectedObject, FlowUpdate, InferenceResult


def extract_boxes(result: Any) -> List[Tuple[List[int], str]]:
    """从 InferenceResult / CaptureResult / FlowUpdate / json_results 中提取检测框。

    返回 ``[(box, label), ...]``，其中 ``box = [x1, y1, x2, y2]``，与 ``preview_utils.draw_boxes`` 对齐。
    """
    boxes: List[Tuple[List[int], str]] = []
    if result is None:
        return boxes

    if isinstance(result, (CaptureResult, FlowUpdate)):
        result = result.json_results
    if isinstance(result, InferenceResult):
        result = result.last

    if not hasattr(result, "by_image"):
        return boxes

    for img in result.by_image:
        for obj in img.results:
            x1, y1, x2, y2 = obj.bbox
            boxes.append(([int(x1), int(y1), int(x2), int(y2)], obj.category_name))
    return boxes


def extract_okng(result: Any) -> str:
    """从整体结果中提取 OK/NG 字符串。"""
    if result is None:
        return "NG"
    if isinstance(result, (CaptureResult, FlowUpdate)):
        return result.okng
    if isinstance(result, InferenceResult):
        return result.okng
    if hasattr(result, "okng"):
        return str(result.okng)
    if isinstance(result, dict):
        return str(result.get("okng", "NG"))
    return "NG"


def extract_summary(result: Any) -> str:
    """从 json_results 中提取可读摘要。"""
    if result is None:
        return ""
    if isinstance(result, (CaptureResult, FlowUpdate)):
        result = result.json_results
    if isinstance(result, InferenceResult):
        result = result.last

    if not hasattr(result, "by_image") or not result.by_image:
        return ""

    lines: List[str] = []
    for idx, img in enumerate(result.by_image):
        summary = img.result_summary
        if summary:
            lines.append(f"[图{idx}] {summary}")
        else:
            reason = img.reason or ""
            lines.append(f"[图{idx}] {reason}")
    return "\n".join(lines)


def _normalize_reason_value(value: Any) -> List[str]:
    if value is None:
        return []
    items = value if isinstance(value, (list, tuple)) else [value]
    return [str(x).strip() for x in items if str(x).strip()]


def extract_reason(result: Any) -> str:
    """从推理结果对象或原始字典中提取判定原因。"""
    if result is None:
        return ""
    if isinstance(result, (CaptureResult, FlowUpdate)):
        result = result.json_results
    if isinstance(result, InferenceResult):
        result = result.last

    reasons: List[str] = []
    if hasattr(result, "by_image") and result.by_image:
        for img in result.by_image:
            for text in _normalize_reason_value(getattr(img, "reason", None)):
                if text not in reasons:
                    reasons.append(text)
    elif hasattr(result, "reason"):
        for text in _normalize_reason_value(getattr(result, "reason", None)):
            if text not in reasons:
                reasons.append(text)
    elif isinstance(result, dict):
        node = result.get("last") if isinstance(result.get("last"), dict) else result
        by_image = node.get("by_image") if isinstance(node, dict) else None
        if isinstance(by_image, list):
            for img in by_image:
                if isinstance(img, dict):
                    for text in _normalize_reason_value(img.get("reason")):
                        if text not in reasons:
                            reasons.append(text)
        if not reasons:
            for text in _normalize_reason_value(result.get("reason")):
                if text not in reasons:
                    reasons.append(text)
    return "；".join(reasons)


def count_results(result: Any) -> int:
    """统计检测目标总数。"""
    return len(extract_boxes(result))
