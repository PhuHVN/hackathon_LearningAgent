from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from learing_agent import __version__
from learing_agent.agent.orchestrator import AgentOrchestrator
from learing_agent.config import Settings, get_settings
from learing_agent.rag.compare import CompareMode
from learing_agent.rag.pipeline import ocr_health_probe
from learing_agent.rag.router import KbFocus


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    kb_focus: KbFocus = "auto"
    """auto: bật đối chiếu khi câu hỏi có từ như 'so sánh', 'khác nhau'; on/off: ép."""
    compare_mode: CompareMode = "auto"
    session_id: str | None = None
    user_id: str | None = None


class ChatResponse(BaseModel):
    track: Literal["marketing"] = "marketing"
    kb_focus: KbFocus
    compare_mode: CompareMode
    compare_mode_active: bool
    kb_collections_used: list[str]
    kb_route_reason: str
    llm_provider: str
    llm_detail: str
    answer: str
    citations: list[dict[str, Any]]
    request_id: str
    cost_per_answer_usd: float
    budget_warning: str | None = None


def _usage_tokens_payload(
    orch: AgentOrchestrator,
    settings: Settings,
    *,
    days: int = 14,
) -> dict[str, Any]:
    """Payload JSON cho token usage (dùng chung /v1/usage/tokens và /v1/cost/overview)."""
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    today = orch.ledger.token_totals_for_day(day)
    by_provider = orch.ledger.token_by_provider_today()
    series = orch.ledger.token_usage_by_day(days=days)
    limit = int(settings.daily_token_limit)
    return {
        "day_utc": day,
        "today": today,
        "by_provider_today": by_provider,
        "daily_token_limit": limit,
        "usage_vs_limit_pct": round(100.0 * today["total"] / limit, 2) if limit > 0 else None,
        "series": series,
        "cost_db_path": str(settings.cost_db_path.resolve()),
        "hint": (
            "Số liệu tăng sau mỗi POST /v1/chat thành công. "
            "Nếu today vẫn 0: chưa có chat trong ngày (UTC) hoặc đang đọc nhầm file cost.db — xem cost_db_path."
        ),
    }


def create_app() -> FastAPI:
    settings = get_settings()
    orch = AgentOrchestrator(settings)

    app = FastAPI(title="Marketing RAG Agent (Logistics)", version=__version__)

    # Enable CORS for frontend
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list(),
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "env": settings.app_env, "scope": "marketing"}

    @app.get("/v1/health/llm")
    def health_llm() -> dict[str, Any]:
        """Kiểm tra cấu hình Gemini và Ollama có sẵn sàng (backup) không."""
        base = settings.ollama_base_url.rstrip("/")
        out: dict[str, Any] = {
            "gemini_api_key_configured": bool(settings.gemini_api_key.strip()),
            "gemini_model": settings.gemini_model,
            "ollama_backup_enabled": bool(settings.ollama_backup_enabled),
            "ollama_base_url": base,
            "ollama_model": settings.ollama_model,
            "ollama_reachable": False,
            "ollama_models_has_configured": False,
        }
        try:
            r = httpx.get(f"{base}/api/tags", timeout=3.0)
            out["ollama_reachable"] = r.status_code == 200
            if r.status_code == 200:
                data = r.json()
                names = [m.get("name", "") for m in (data.get("models") or [])]
                want = settings.ollama_model.strip()
                out["ollama_models_has_configured"] = any(
                    n == want or n.split(":")[0] == want.split(":")[0] for n in names
                )
                out["ollama_models_installed"] = names[:32]
        except Exception:
            out["ollama_reachable"] = False
        return out

    @app.get("/v1/health/ocr")
    def health_ocr() -> dict[str, Any]:
        """OCR khi ingest ảnh: cần pip (Pillow, pytesseract) + Tesseract binary (PATH hoặc OCR_TESSERACT_CMD)."""
        return ocr_health_probe(settings)

    @app.post("/v1/chat", response_model=ChatResponse)
    def chat(req: ChatRequest) -> ChatResponse:
        res = orch.chat(
            query=req.message,
            session_id=req.session_id,
            user_id=req.user_id,
            kb_focus=req.kb_focus,
            compare_mode=req.compare_mode,
        )
        total = orch.ledger.request_total_usd(res.request_id)
        return ChatResponse(
            kb_focus=req.kb_focus,
            compare_mode=req.compare_mode,
            compare_mode_active=res.compare_mode_active,
            kb_collections_used=res.kb_collections_used,
            kb_route_reason=res.kb_route_reason,
            llm_provider=res.llm_provider,
            llm_detail=res.llm_detail,
            answer=res.answer,
            citations=res.citations,
            request_id=res.request_id,
            cost_per_answer_usd=round(total, 6),
            budget_warning=res.budget_warning,
        )

    @app.get("/v1/cost/daily")
    def cost_daily() -> dict[str, Any]:
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return {"day_utc": day, "total_usd": orch.ledger.daily_total_usd(day)}

    @app.get("/v1/cost/top-components")
    def cost_top(limit: int = 8) -> dict[str, Any]:
        return {"top": orch.ledger.top_components(limit=limit)}

    @app.get("/v1/cost/summary")
    def cost_summary(group_by: Literal["day", "month", "user_id", "request_id", "session_id", "task_type", "query"] = "day") -> dict[str, Any]:
        return {"group_by": group_by, "rows": orch.ledger.summary(group_by=group_by)}

    @app.get("/v1/usage/tokens")
    def usage_tokens(days: int = 14) -> dict[str, Any]:
        """Tổng token (prompt/completion) theo ngày UTC; nguồn từ Gemini/Ollama khi API trả usage."""
        return _usage_tokens_payload(orch, settings, days=days)

    @app.get("/v1/cost/overview")
    def cost_overview(
        token_days: int = 14,
        top_components: int = 8,
        cost_rows_day: int = 14,
        cost_rows_user: int = 10,
    ) -> dict[str, Any]:
        """
        JSON tổng hợp cho FE: token + chi phí USD (một request thay vì gọi nhiều endpoint).
        """
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        daily = orch.ledger.daily_total_usd(day)
        budget = float(settings.daily_budget_usd)
        tokens = _usage_tokens_payload(orch, settings, days=max(1, min(token_days, 90)))
        return {
            "api_version": __version__,
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "day_utc": day,
            "tokens": {k: v for k, v in tokens.items() if k != "hint"},
            "tokens_hint": tokens.get("hint"),
            "llm_pricing": {
                "mode": "usd_per_1m_tokens" if settings.llm_pricing_uses_1m_tokens() else "legacy_usd_per_1k",
                "usd_per_1m_input_tokens": float(settings.usd_per_1m_input_tokens),
                "usd_per_1m_output_tokens": float(settings.usd_per_1m_output_tokens),
                "usd_per_1k_input_tokens": float(settings.usd_per_1k_input_tokens),
                "usd_per_1k_output_tokens": float(settings.usd_per_1k_output_tokens),
                "ledger_unit_usd_token_prompt": settings.ledger_unit_usd_token_prompt(),
                "ledger_unit_usd_token_completion": settings.ledger_unit_usd_token_completion(),
                "ledger_unit_usd_llm_input_est": settings.ledger_unit_usd_llm_input_est(),
                "ledger_unit_usd_llm_output_est": settings.ledger_unit_usd_llm_output_est(),
            },
            "cost_usd": {
                "today_total": daily,
                "daily_budget_usd": budget,
                "budget_remaining_usd": max(0.0, budget - daily) if budget > 0 else None,
                "budget_exceeded": bool(budget > 0 and daily >= budget),
                "top_components": orch.ledger.top_components(limit=max(1, min(top_components, 32))),
                "by_day": orch.ledger.summary(group_by="day")[: max(1, min(cost_rows_day, 90))],
                "by_user_id": orch.ledger.summary(group_by="user_id")[: max(1, min(cost_rows_user, 100))],
            },
            "links": {
                "dashboard_html": "/v1/cost/dashboard",
                "tokens_only": "/v1/usage/tokens",
                "daily_usd": "/v1/cost/daily",
            },
        }

    @app.get("/v1/cost/dashboard", response_class=HTMLResponse)
    def cost_dashboard() -> str:
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        daily = orch.ledger.daily_total_usd(day)
        top = orch.ledger.top_components(8)
        rows_day = orch.ledger.summary(group_by="day")[:14]
        rows_user = orch.ledger.summary(group_by="user_id")[:10]
        budget = float(settings.daily_budget_usd)
        budget_line = f"<p>Ngân sách/ngày: <b>{budget:.2f} USD</b> (0 = tắt)</p>" if budget > 0 else "<p>Ngân sách/ngày: <b>tắt</b></p>"
        top_html = "".join(f"<tr><td>{t['component']}</td><td>{t['total_usd']:.6f}</td></tr>" for t in top)
        day_html = "".join(f"<tr><td>{r['bucket']}</td><td>{r['total_usd']:.6f}</td><td>{r['events']}</td></tr>" for r in rows_day)
        user_html = "".join(f"<tr><td>{r['bucket']}</td><td>{r['total_usd']:.6f}</td><td>{r['events']}</td></tr>" for r in rows_user)

        tok = orch.ledger.token_totals_for_day(day)
        tok_series = orch.ledger.token_usage_by_day(days=14)
        tok_prov = orch.ledger.token_by_provider_today()
        tlim = int(settings.daily_token_limit)
        bar_pct = min(100.0, (100.0 * tok["total"] / tlim)) if tlim > 0 else 0.0
        bar_block = ""
        if tlim > 0:
            bar_block = f"""
<div class="bar-wrap"><div class="bar-fill" style="width:{bar_pct:.1f}%"></div></div>
<p class="muted">{tok['total']:,} / {tlim:,} tokens ({bar_pct:.1f}%)</p>"""
        else:
            bar_block = '<p class="muted">Đặt <code>DAILY_TOKEN_LIMIT</code> trong .env để hiện vạch giới hạn (giống usage vs cap).</p>'

        prov_rows = "".join(
            f"<tr><td>{p}</td><td>{v['prompt']:,}</td><td>{v['completion']:,}</td><td>{v['total']:,}</td></tr>"
            for p, v in sorted(tok_prov.items(), key=lambda x: -x[1]["total"])
        )
        if not prov_rows:
            prov_rows = "<tr><td colspan=4>Chưa có dữ liệu token hôm nay (gọi /v1/chat trước).</td></tr>"

        tok_day_rows = "".join(
            f"<tr><td>{r['day']}</td><td>{r['prompt']:,}</td><td>{r['completion']:,}</td><td>{r['total']:,}</td></tr>"
            for r in tok_series[:14]
        )
        if not tok_day_rows:
            tok_day_rows = "<tr><td colspan=4>Chưa có lịch sử token.</td></tr>"

        return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>Usage &amp; cost — Marketing RAG</title>
<style>
:root {{ --bg:#0d1117; --card:#161b22; --bd:#30363d; --tx:#e6edf3; --muted:#8b949e; --accent:#58a6ff; --ok:#3fb950; }}
body {{ font-family: ui-sans-serif, system-ui, sans-serif; margin: 0; background: var(--bg); color: var(--tx); line-height: 1.5; }}
.wrap {{ max-width: 1040px; margin: 0 auto; padding: 28px 20px 48px; }}
h1 {{ font-size: 1.35rem; font-weight: 600; margin-bottom: 8px; }}
h2 {{ font-size: 1.05rem; margin-top: 32px; margin-bottom: 12px; color: var(--muted); font-weight: 600; }}
p {{ margin: 8px 0; }}
.muted {{ color: var(--muted); font-size: 0.9rem; }}
code {{ background: var(--card); padding: 2px 6px; border-radius: 4px; font-size: 0.85em; }}
.grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; margin-top: 16px; }}
.card {{ background: var(--card); border: 1px solid var(--bd); border-radius: 10px; padding: 16px; }}
.card .label {{ color: var(--muted); font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.04em; }}
.card .val {{ font-size: 1.5rem; font-weight: 600; font-variant-numeric: tabular-nums; margin-top: 6px; }}
.bar-wrap {{ height: 8px; background: var(--bd); border-radius: 4px; overflow: hidden; margin-top: 12px; max-width: 480px; }}
.bar-fill {{ height: 100%; background: linear-gradient(90deg, var(--accent), var(--ok)); border-radius: 4px; }}
table {{ border-collapse: collapse; width: 100%; max-width: 960px; font-size: 0.92rem; }}
td, th {{ border: 1px solid var(--bd); padding: 10px 12px; text-align: left; }}
th {{ background: var(--card); color: var(--muted); font-weight: 600; }}
tr:hover td {{ background: rgba(255,255,255,0.03); }}
.sep {{ border-top: 1px solid var(--bd); margin: 40px 0; }}
</style>
</head><body>
<div class="wrap">
<h1>Usage &amp; cost (UTC)</h1>
<p class="muted">Phiên bản API · Token từ Gemini (usage_metadata) / Ollama (prompt_eval_count, eval_count); nếu thiếu thì ước lượng theo độ dài.</p>

<h2>Token hôm nay ({day})</h2>
<div class="grid">
  <div class="card"><div class="label">Prompt</div><div class="val">{tok["prompt"]:,}</div></div>
  <div class="card"><div class="label">Completion</div><div class="val">{tok["completion"]:,}</div></div>
  <div class="card"><div class="label">Total</div><div class="val">{tok["total"]:,}</div></div>
</div>
{bar_block}

<h2>Theo provider (hôm nay)</h2>
<table><thead><tr><th>Provider</th><th>Prompt</th><th>Completion</th><th>Total</th></tr></thead><tbody>{prov_rows}</tbody></table>

<h2>Lịch sử 14 ngày</h2>
<table><thead><tr><th>Ngày</th><th>Prompt</th><th>Completion</th><th>Total</th></tr></thead><tbody>{tok_day_rows}</tbody></table>

<div class="sep"></div>
<h2>Chi phí (USD)</h2>
<p>Hôm nay: <b>{daily:.6f} USD</b></p>
{budget_line}
<h2>Top thành phần chi phí</h2>
<table><tr><th>Component</th><th>Total USD</th></tr>{top_html}</table>
<h2>Theo ngày</h2>
<table><tr><th>Day</th><th>Total USD</th><th>Events</th></tr>{day_html}</table>
<h2>Theo user_id</h2>
<table><tr><th>User</th><th>Total USD</th><th>Events</th></tr>{user_html}</table>
<p class="muted" style="margin-top:24px">JSON: <code>GET /v1/cost/overview</code> (tổng hợp FE) · <code>GET /v1/usage/tokens</code> · <code>GET /v1/cost/daily</code></p>
</div>
</body></html>"""

    return app


app = create_app()
