from learing_agent.rag.kb import KB_COMPANY_POLICIES, KB_MARKETING_SWAMP
from learing_agent.rag.router import route_kb_collections


def test_kb_focus_explicit() -> None:
    cols, reason = route_kb_collections(kb_focus="marketing_swamp", query="anything")
    assert cols == [KB_MARKETING_SWAMP]
    assert "marketing" in reason


def test_auto_marketing_query() -> None:
    cols, _ = route_kb_collections(kb_focus="auto", query="ROI TikTok campaign voucher")
    assert KB_MARKETING_SWAMP in cols
    assert len(cols) == 1


def test_auto_company_query() -> None:
    cols, _ = route_kb_collections(kb_focus="auto", query="Chính sách bảo hiểm và bồi thường đầy đủ nội dung")
    assert cols == [KB_COMPANY_POLICIES]


def test_auto_contract_routes_company() -> None:
    cols, reason = route_kb_collections(kb_focus="auto", query="Nội dung hợp đồng gồm những thông tin chính nào?")
    assert cols == [KB_COMPANY_POLICIES]
    assert "company" in reason


def test_auto_no_keyword_searches_both() -> None:
    cols, reason = route_kb_collections(kb_focus="auto", query="xin chào")
    assert KB_COMPANY_POLICIES in cols and KB_MARKETING_SWAMP in cols
    assert "both" in reason
