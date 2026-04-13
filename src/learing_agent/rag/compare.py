"""Chế độ so sánh / đối chiếu đa nguồn (campaign, file, thời kỳ...)."""

from __future__ import annotations

from typing import Literal

CompareMode = Literal["auto", "on", "off"]

# Từ khóa gợi ý cần đối chiếu nhiều nguồn (heuristic nhẹ).
_COMPARE_HINTS_VI = (
    "so sánh",
    "sosanh",
    "đối chiếu",
    "doi chieu",
    "khác nhau",
    "khac nhau",
    "giữa các",
    "giua cac",
    "hơn nhau",
    "hon nhau",
    "tương quan",
    "tuong quan",
    "nên chọn",
    "nen chon",
    "campaign nào",
    "chien dich nao",
    "chiến dịch nào",
    "tốt hơn",
    "tot hon",
    "ưu điểm",
    "uu diem",
    "nhược điểm",
    "nhuoc diem",
)
_COMPARE_HINTS_EN = (
    "compare",
    "versus",
    " vs ",
    "difference",
    "which campaign",
    "better than",
)


def query_suggests_compare(query: str) -> bool:
    q = query.lower()
    return any(h in q for h in _COMPARE_HINTS_VI) or any(h in q for h in _COMPARE_HINTS_EN)


def effective_compare_mode(*, mode: CompareMode, query: str) -> bool:
    """auto: bật nếu câu hỏi có tín hiệu so sánh; on/off: ép bật/tắt."""
    if mode == "on":
        return True
    if mode == "off":
        return False
    return query_suggests_compare(query)
