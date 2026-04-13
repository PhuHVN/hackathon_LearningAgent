from __future__ import annotations

from typing import Literal

from learing_agent.rag.kb import KB_COMPANY_POLICIES, KB_MARKETING_SWAMP

KbFocus = Literal["auto", "company_policies", "marketing_swamp", "both"]

# Từ khóa tiếng Việt / Anh — heuristic nhẹ (Marketing-first; vẫn tách KB chính sách vs swamp).
_COMPANY_HINTS = (
    "chính sách",
    "chinh sach",
    "chính sách công ty",
    "quy định công ty",
    "quy dinh cong ty",
    "hợp đồng",
    "hop dong",
    "điều khoản",
    "dieu khoan",
    "nội quy",
    "noi quy",
    "pháp lý",
    "phap ly",
    "bảo mật thông tin",
    "bao mat thong tin",
    "bảo hiểm",
    "bao hiem",
    "bồi thường",
    "boi thuong",
    "đóng gói",
    "dong goi",
    "bảng giá",
    "bang gia",
    "cước",
    "cuoc",
    "phí vận chuyển",
    "phi van chuyen",
    "air",
    "quy định",
    "quy dinh",
    "tiêu chuẩn",
    "tieu chuan",
    "den bù",
    "den bu",
    "khiếu nại",
    "khieu nai",
    "terms",
    "compliance",
    "nda",
)

_MARKETING_HINTS = (
    "voucher",
    "campaign",
    "chiến dịch",
    "chien dich",
    "tiktok",
    "facebook",
    "roi",
    "banner",
    "email marketing",
    "sentiment",
    "csat",
    "feedback",
    "mã giảm",
    "ma giam",
    "khách hàng tier",
    "poster",
)


def route_kb_collections(*, kb_focus: KbFocus, query: str) -> tuple[list[str], str]:
    """
    Trả về (danh_sách_collection, lý_do_ngắn).
    Phạm vi sản phẩm: Marketing — mặc định ưu tiên KB marketing khi không có tín hiệu chính sách.
    """
    if kb_focus == "company_policies":
        return [KB_COMPANY_POLICIES], "kb_focus=company_policies"
    if kb_focus == "marketing_swamp":
        return [KB_MARKETING_SWAMP], "kb_focus=marketing_swamp"
    if kb_focus == "both":
        return [KB_COMPANY_POLICIES, KB_MARKETING_SWAMP], "kb_focus=both"

    q = query.lower()
    c = sum(1 for h in _COMPANY_HINTS if h in q)
    m = sum(1 for h in _MARKETING_HINTS if h in q)
    # Không cộng bias marketing: tránh câu hỏi chính sách/hợp đồng bị ép sang KB marketing.

    if c > m and c > 0:
        return [KB_COMPANY_POLICIES], "auto:company_signals"
    if m > c and m > 0:
        return [KB_MARKETING_SWAMP], "auto:marketing_signals"
    if c == 0 and m == 0:
        # Không đoán được — tìm cả hai KB (tránh chỉ trả feedback khi hỏi chung/nội dung không khớp hint cũ).
        return [KB_COMPANY_POLICIES, KB_MARKETING_SWAMP], "auto:both_no_signal"
    return [KB_COMPANY_POLICIES, KB_MARKETING_SWAMP], "auto:ambiguous_both"
