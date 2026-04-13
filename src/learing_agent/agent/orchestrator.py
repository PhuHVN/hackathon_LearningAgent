from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from learing_agent.config import Settings, get_settings
from learing_agent.cost.ledger import CostLedger
from learing_agent.llm.gateway import generate_primary_then_backup
from learing_agent.rag.compare import CompareMode, effective_compare_mode
from learing_agent.rag.pipeline import RAGStore, merge_adjacent_chunks, trim_hits_by_max_chars
from learing_agent.rag.router import KbFocus, route_kb_collections
from learing_agent.tracks import marketing

TRACK_MARKETING: Literal["marketing"] = "marketing"


def _est_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _citation_body(raw: str, max_chars: int) -> str:
    if max_chars <= 0 or len(raw) <= max_chars:
        return raw
    return raw[:max_chars] + "\n[...citation đã cắt theo CITATION_TEXT_MAX_CHARS]"


@dataclass
class ChatResult:
    answer: str
    citations: list[dict[str, Any]]
    request_id: str
    budget_warning: str | None
    kb_collections_used: list[str]
    kb_route_reason: str
    llm_provider: str
    llm_detail: str
    compare_mode_active: bool


class AgentOrchestrator:
    """Marketing RAG: đa-KB (chính sách / marketing swamp) + bảng CSV mẫu + Gemini → Ollama + cost ledger."""

    embed_dim: int = 384

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.ledger = CostLedger(self.settings.cost_db_path)
        self._store: RAGStore | None = None

    def _get_store(self) -> RAGStore:
        if self._store is None:
            self._store = RAGStore(self.settings.chroma_path, self.settings.embed_model_name)
        return self._store

    def _fingerprint(self, kb_focus: KbFocus, query: str, *, compare: bool) -> str:
        raw = f"marketing::{kb_focus}::cmp={compare}::{query.strip().lower()}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def _system_prompt(self, *, compare: bool) -> str:
        compare_block = ""
        if compare:
            compare_block = (
                "\n## ĐỐI CHIẾU ĐA NGUỒN (bật cho câu hỏi so sánh / chọn lựa giữa chiến dịch hoặc nhiều file)\n"
                "1. **Đọc toàn bộ** RAG_SNIPPETS và STRUCTURED_ROWS liên quan; gom thông tin **theo từng chiến dịch / nguồn / kênh** khi có.\n"
                "2. **So sánh có cấu trúc**: đưa ra bảng hoặc cột (VD: tên campaign, kênh, ngân sách, ROI, thời gian, điểm khác biệt).\n"
                "3. **Loại trùng**: nếu hai snippet nói cùng một ý, chỉ trình bày một lần; ghi rõ nguồn.\n"
                "4. **Chỉ trả lời phần cần cho câu hỏi** — không liệt kê dữ liệu không dùng để đối chiếu.\n"
                "5. Nếu thiếu dữ liệu để so (thiếu một campaign hoặc một chỉ số), **nêu rõ** thiếu gì và từ file nào cần bổ sung.\n"
            )
        return (
            "Bạn là AI assistant nội bộ công ty logistics — phòng **MARKETING** (campaign, voucher, CSAT, feedback).\n"
            "Người dùng là nhân viên nội bộ đang cần câu trả lời rõ ràng, chuyên nghiệp.\n\n"
            "## QUY TẮC TRẢ LỜI (bắt buộc)\n"
            "1. **Chỉ dùng thông tin trong CONTEXT** (RAG_SNIPPETS + STRUCTURED_ROWS). Không bịa số liệu, không suy đoán ngoài KB.\n"
            "2. Nếu dữ liệu chưa đủ hoặc không tìm thấy, nói rõ: phần nào thiếu, cần bổ sung nguồn gì.\n"
            "3. Trả lời bằng **tiếng Việt**, giọng văn chuyên nghiệp doanh nghiệp.\n\n"
            "## ĐỊNH DẠNG BÁO CÁO\n"
            "Luôn trình bày theo dạng báo cáo nội bộ:\n\n"
            "**Tiêu đề**: tóm tắt nội dung trả lời (1 dòng ngắn gọn).\n\n"
            "**Tóm tắt**: 2-3 câu trả lời trọng tâm; nhân viên đọc đây là đủ nắm được ý chính.\n\n"
            "**Chi tiết**:\n"
            "- Liệt kê theo dạng bảng hoặc danh sách đánh số.\n"
            "- Nếu dữ liệu là CSV (feedback, campaign, voucher...): diễn giải bằng ngôn ngữ tự nhiên,\n"
            "  KHÔNG trả về dòng CSV thô hay tên field/column.\n"
            "  Ví dụ thay vì: `FB0000009,ORD0002194,KH01770,Standard,Express,...`\n"
            "  Viết: \"Khách KH01770 (hạng Standard) phản hồi đơn ORD0002194 — 4 sao, tuyến HCM-Guangzhou, nhận xét: '...'.\"\n"
            "- Với số liệu: ghi rõ đơn vị (VND, %, số lượng).\n"
            "- Với thời gian: ghi rõ tháng/quý/năm.\n\n"
            "**Ghi chú** (nếu có): cảnh báo, lưu ý nghiệp vụ, hạn chế dữ liệu.\n\n"
            "**Nguồn dữ liệu**: liệt kê tên file nguồn (trường `source` trong metadata) đã sử dụng.\n\n"
            f"{compare_block}"
            "## BUSINESS RULES\n"
            f"{marketing.business_rules_card()}"
        )

    def _maybe_warn_budget(self) -> str | None:
        cap = float(self.settings.daily_budget_usd)
        if cap <= 0:
            return None
        spent = self.ledger.daily_total_usd()
        if spent >= cap:
            return f"Cảnh báo: chi phí ước tính trong ngày ({spent:.4f} USD) đã vượt ngưỡng {cap:.2f} USD."
        if spent >= 0.8 * cap:
            return f"Cảnh báo: đã dùng ~{spent/cap*100:.0f}% ngân sách ngày ({spent:.4f}/{cap:.2f} USD)."
        return None

    def chat(
        self,
        *,
        query: str,
        session_id: str | None,
        user_id: str | None,
        kb_focus: KbFocus = "auto",
        compare_mode: CompareMode = "auto",
    ) -> ChatResult:
        request_id = str(uuid.uuid4())
        task_type = "rag_answer"
        compare_on = effective_compare_mode(mode=compare_mode, query=query)
        fp = self._fingerprint(kb_focus, query, compare=compare_on)
        track = TRACK_MARKETING

        collections, route_reason = route_kb_collections(kb_focus=kb_focus, query=query)

        store = self._get_store()
        self.ledger.log(
            request_id=request_id,
            session_id=session_id,
            user_id=user_id,
            task_type=task_type,
            component="embedding_query",
            units=float(self.embed_dim),
            unit_usd=float(self.settings.usd_per_1m_embed_dims) / 1_000_000.0,
            meta={
                "query_fingerprint": fp,
                "track": track,
                "kb_collections": ",".join(collections),
                "kb_route": route_reason,
                "compare_mode": compare_mode,
                "compare_active": compare_on,
            },
        )

        k_retrieve = (
            max(1, int(self.settings.rag_top_k_compare))
            if compare_on
            else max(1, int(self.settings.rag_top_k))
        )

        try:
            hits = store.query_merge(collections, query, k_retrieve)
        except Exception:
            hits = []

        if self.settings.rag_expand_full_source and hits:
            by_kb: dict[str, set[str]] = {}
            for h in hits:
                kb = h.get("kb") or ""
                meta = h.get("metadata") or {}
                src = meta.get("source")
                if kb and src is not None:
                    by_kb.setdefault(kb, set()).add(str(src))
            max_per = int(self.settings.rag_max_chunks_per_source)
            expanded: list[dict] = []
            for kb_name, srcs in by_kb.items():
                expanded.extend(
                    store.fetch_all_chunks_for_sources(kb_name, srcs, max_chunks_per_source=max_per)
                )
            seen_ids: set[str] = set()
            deduped: list[dict] = []
            for h in expanded:
                hid = str(h.get("id", ""))
                if hid in seen_ids:
                    continue
                seen_ids.add(hid)
                deduped.append(h)
            hits = merge_adjacent_chunks(deduped, self.settings.chunk_overlap)

        hits = trim_hits_by_max_chars(hits, self.settings.rag_max_context_chars)

        self.ledger.log(
            request_id=request_id,
            session_id=session_id,
            user_id=user_id,
            task_type=task_type,
            component="retrieval",
            units=float(len(hits)),
            unit_usd=float(self.settings.usd_per_retrieval_call),
            meta={"query_fingerprint": fp, "track": track, "kb_collections": ",".join(collections)},
        )

        cmax = int(self.settings.citation_text_max_chars)
        rag_sources: set[str] = set()
        citations = []
        for h in hits:
            src = (h.get("metadata") or {}).get("source")
            if src is not None:
                rag_sources.add(str(src))
            citations.append(
                {
                    "id": h["id"],
                    "kb": h.get("kb"),
                    "source": src,
                    "chunk_index": (h.get("metadata") or {}).get("chunk_index"),
                    "chunk_total": (h.get("metadata") or {}).get("chunk_total"),
                    "text": _citation_body((h.get("text") or ""), cmax),
                }
            )
        sample_dir = self.settings.data_root / "data" / "sample"
        structured = marketing.structured_context(
            sample_dir,
            query,
            exclude_sources=rag_sources,
            max_rows=int(self.settings.structured_max_rows),
        )

        context_blocks: list[str] = []
        for h in hits:
            meta = h.get("metadata") or {}
            kb = h.get("kb", "")
            context_blocks.append(f"[{h['id']}] [{kb}] ({meta.get('source')}) {h.get('text')}")
        context = "\n\n".join(context_blocks) if context_blocks else "(Không có snippet RAG — chưa ingest đúng collection hoặc KB trống.)"

        compare_note = ""
        if compare_on:
            compare_note = (
                "\nCOMPARE_MODE: on\n"
                "Nhiệm vụ: đối chiếu nội dung giữa các snippet/structured liên quan; "
                "chỉ trích xuất thông tin cần để trả lời; trình bày khác biệt hoặc điểm chung theo từng chiến dịch/kênh nếu có.\n"
            )

        user_prompt = (
            f"USER_QUERY:\n{query}\n"
            f"{compare_note}"
            f"\nKB_COLLECTIONS_USED: {', '.join(collections)}\n"
            f"STRUCTURED_ROWS:\n{structured}\n\n"
            f"RAG_SNIPPETS:\n{context}\n"
        )

        system = self._system_prompt(compare=compare_on)
        in_tokens = _est_tokens(system + user_prompt)
        out_tokens_cap = int(self.settings.llm_max_output_tokens)

        outcome = generate_primary_then_backup(
            self.settings,
            system=system,
            user=user_prompt,
            max_out=out_tokens_cap,
        )
        answer = outcome.text.strip()
        out_tokens = outcome.out_tokens_est
        if not answer:
            answer = (
                "Không gọi được Gemini/Ollama. Kiểm tra GEMINI_API_KEY và/hoặc Ollama. "
                "Tóm tắt nhanh từ KB:\n"
                + user_prompt[:4000]
            )
            out_tokens = _est_tokens(answer)
            outcome_detail = outcome.detail
            provider = "none"
        else:
            outcome_detail = outcome.detail
            provider = outcome.provider

        model_label = self.settings.gemini_model if provider == "gemini" else self.settings.ollama_model
        has_pt = outcome.prompt_tokens is not None
        has_ct = outcome.completion_tokens is not None
        if has_pt and has_ct:
            token_src = "api"
        elif has_pt or has_ct:
            token_src = "partial_api"
        else:
            token_src = "estimate"
        prompt_tok = outcome.prompt_tokens if outcome.prompt_tokens is not None else in_tokens
        completion_tok = outcome.completion_tokens if outcome.completion_tokens is not None else out_tokens

        # Chỉ tính USD phần LLM khi gọi Gemini; Ollama / fallback không tính (vẫn ghi units để thống kê token).
        llm_usd = 1.0 if provider == "gemini" else 0.0

        self.ledger.log(
            request_id=request_id,
            session_id=session_id,
            user_id=user_id,
            task_type=task_type,
            component="llm_input_tokens_est",
            units=float(in_tokens),
            unit_usd=self.settings.ledger_unit_usd_llm_input_est() * llm_usd,
            meta={
                "query_fingerprint": fp,
                "track": track,
                "llm_provider": provider,
                "model": model_label,
                "llm_detail": outcome_detail,
            },
        )
        self.ledger.log(
            request_id=request_id,
            session_id=session_id,
            user_id=user_id,
            task_type=task_type,
            component="llm_output_tokens_est",
            units=float(out_tokens),
            unit_usd=self.settings.ledger_unit_usd_llm_output_est() * llm_usd,
            meta={"query_fingerprint": fp, "track": track, "llm_provider": provider, "model": model_label},
        )
        self.ledger.log(
            request_id=request_id,
            session_id=session_id,
            user_id=user_id,
            task_type=task_type,
            component="token_prompt",
            units=float(prompt_tok),
            unit_usd=self.settings.ledger_unit_usd_token_prompt() * llm_usd,
            meta={
                "query_fingerprint": fp,
                "track": track,
                "llm_provider": provider,
                "model": model_label,
                "token_source": token_src,
            },
        )
        self.ledger.log(
            request_id=request_id,
            session_id=session_id,
            user_id=user_id,
            task_type=task_type,
            component="token_completion",
            units=float(completion_tok),
            unit_usd=self.settings.ledger_unit_usd_token_completion() * llm_usd,
            meta={
                "query_fingerprint": fp,
                "track": track,
                "llm_provider": provider,
                "model": model_label,
                "token_source": token_src,
            },
        )

        self.ledger.log(
            request_id=request_id,
            session_id=session_id,
            user_id=user_id,
            task_type="cost_per_answer",
            component="answer_total_marker",
            units=1.0,
            unit_usd=0.0,
            meta={"query_fingerprint": fp, "track": track},
        )

        return ChatResult(
            answer=answer,
            citations=citations,
            request_id=request_id,
            budget_warning=self._maybe_warn_budget(),
            kb_collections_used=list(collections),
            kb_route_reason=route_reason,
            llm_provider=provider,
            llm_detail=outcome_detail,
            compare_mode_active=compare_on,
        )
