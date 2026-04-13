from __future__ import annotations

from pathlib import Path

import pandas as pd

_FEEDBACK_COLS = ["feedback_id", "customer_id", "customer_tier", "rating", "feedback_text", "text", "sentiment", "week", "created_at", "phan_loai_nps"]
_CAMPAIGN_COLS = ["campaign_id", "name", "budget_vnd", "channel", "roi_pct", "start_date", "end_date"]
_VOUCHER_COLS = ["code", "tier", "max_uses", "uses", "status"]

def _safe_read(path: Path) -> pd.DataFrame | None:
    try:
        return pd.read_csv(path)
    except Exception:
        return None


def _select_cols(df: pd.DataFrame, preferred: list[str]) -> pd.DataFrame:
    existing = [c for c in preferred if c in df.columns]
    return df[existing] if existing else df


def load_tables(sample_dir: Path) -> dict[str, pd.DataFrame]:
    tables: dict[str, pd.DataFrame] = {}
    campaigns = _safe_read(sample_dir / "mkt_campaigns.csv")
    if campaigns is not None:
        tables["campaigns"] = _select_cols(campaigns, _CAMPAIGN_COLS)
    vouchers = _safe_read(sample_dir / "mkt_vouchers.csv")
    if vouchers is not None:
        tables["vouchers"] = _select_cols(vouchers, _VOUCHER_COLS)
    feedback = _safe_read(sample_dir / "mkt_feedback.csv")
    if feedback is not None:
        tables["feedback"] = _select_cols(feedback, _FEEDBACK_COLS)
    return tables


def csat_score(rating: float, sentiment: str) -> str:
    s = str(sentiment).lower()
    bump = 0.0
    if s == "positive":
        bump = 0.5
    elif s == "negative":
        bump = -0.5
    score = float(rating) + bump
    return f"{score:.2f} (rating {rating} + sentiment_adj)"


def structured_context(
    sample_dir: Path,
    query: str,
    *,
    exclude_sources: set[str] | None = None,
    max_rows: int = 15,
) -> str:
    """Trả về bảng structured lọc theo query; bỏ bảng nếu source đã có trong RAG (dedup)."""
    q = query.lower()
    t = load_tables(sample_dir)

    skip = exclude_sources or set()
    skip_lower = {s.lower().replace("\\", "/") for s in skip}

    cap = max(1, int(max_rows))
    parts: list[str] = []
    for name, df in t.items():
        csv_name = f"mkt_{name}.csv".lower()
        if any(csv_name in s for s in skip_lower):
            continue

        mask = False
        for col in df.columns:
            mask = mask | df[col].astype(str).str.lower().str.contains(q, na=False)
        sub = df.loc[mask].head(cap)
        if not sub.empty:
            parts.append(f"### {name}\n{sub.to_csv(index=False)}")
    if not parts:
        parts.append("(Không có dòng structured khớp từ khóa rõ ràng — dùng RAG context.)")
    return "\n\n".join(parts)


def business_rules_card() -> str:
    return (
        "- Voucher phải khớp tier khách.\n"
        "- CSAT kết hợp rating (1–5) và sentiment.\n"
        "- Hiệu quả campaign: ROI và kênh (Facebook, TikTok, ...).\n"
    )
