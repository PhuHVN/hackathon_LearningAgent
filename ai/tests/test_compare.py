from learing_agent.rag.compare import effective_compare_mode, query_suggests_compare


def test_query_suggests_compare() -> None:
    assert query_suggests_compare("So sánh ROI giữa hai chiến dịch TikTok và Facebook")
    assert query_suggests_compare("Which campaign is better?")
    assert not query_suggests_compare("Voucher VIP còn hiệu lực không?")


def test_effective_compare_mode() -> None:
    assert effective_compare_mode(mode="on", query="anything")
    assert not effective_compare_mode(mode="off", query="so sánh A và B")
    assert effective_compare_mode(mode="auto", query="đối chiếu kết quả")
    assert not effective_compare_mode(mode="auto", query="báo cáo doanh thu")
