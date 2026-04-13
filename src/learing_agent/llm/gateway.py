from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import httpx

if TYPE_CHECKING:
    from learing_agent.config import Settings

try:
    from google.api_core import exceptions as google_api_exceptions
except ImportError:
    google_api_exceptions = None


@dataclass(frozen=True)
class LLMOutcome:
    text: str
    out_tokens_est: int
    provider: str  # "gemini" | "ollama" | "none"
    detail: str
    """Token từ API khi có (Gemini usage_metadata / Ollama prompt_eval_count+eval_count); None = không có."""
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


def _est_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _extract_gemini_text(resp: object) -> str:
    """Lấy full text; fallback khi resp.text lỗi (multi-part / safety)."""
    try:
        t = getattr(resp, "text", None)
        if t is not None and str(t).strip():
            return str(t).strip()
    except ValueError:
        pass
    parts: list[str] = []
    for cand in getattr(resp, "candidates", None) or []:
        content = getattr(cand, "content", None)
        if not content:
            continue
        for p in getattr(content, "parts", None) or []:
            t = getattr(p, "text", None)
            if t:
                parts.append(t)
    return "\n".join(parts).strip()


def _gemini_prompt_block_reason(resp: object) -> str | None:
    pb = getattr(resp, "prompt_feedback", None)
    if pb is None:
        return None
    br = getattr(pb, "block_reason", None)
    if br is None:
        return None
    s = str(br)
    if "UNSPECIFIED" in s:
        return None
    return s


def _gemini_finish_reasons(resp: object) -> list[str]:
    out: list[str] = []
    for cand in getattr(resp, "candidates", None) or []:
        fr = getattr(cand, "finish_reason", None)
        if fr is not None:
            out.append(str(fr))
    return out


def _gemini_fallback_note(exc: BaseException | None, resp: object | None) -> str:
    if exc is not None:
        return _classify_gemini_exception(exc)
    if resp is None:
        return "gemini_no_response"
    br = _gemini_prompt_block_reason(resp)
    if br:
        return f"gemini_blocked:{br}"
    frs = _gemini_finish_reasons(resp)
    for fr in frs:
        if "SAFETY" in fr or "RECITATION" in fr or "BLOCK" in fr:
            return f"gemini_finish:{fr}"
    return "gemini_empty_response"


def _classify_gemini_exception(exc: BaseException) -> str:
    if google_api_exceptions is not None:
        if isinstance(exc, google_api_exceptions.ResourceExhausted):
            return "gemini_quota_or_resource_exhausted"
        if isinstance(exc, google_api_exceptions.TooManyRequests):
            return "gemini_rate_limit"
        if isinstance(exc, google_api_exceptions.ServiceUnavailable):
            return "gemini_service_unavailable"
        if isinstance(exc, google_api_exceptions.DeadlineExceeded):
            return "gemini_deadline_exceeded"
        if isinstance(exc, google_api_exceptions.GoogleAPIError):
            return f"gemini_api_error:{type(exc).__name__}"
    msg = str(exc).lower()
    if "quota" in msg or "resource exhausted" in msg or "resource_exhausted" in msg:
        return "gemini_quota_exhausted_hint"
    if "429" in msg or "rate limit" in msg:
        return "gemini_rate_limit_hint"
    return f"gemini_error:{type(exc).__name__}"


def _gemini_generate(
    settings: "Settings", system: str, user: str, max_out: int
) -> tuple[str, int, dict, object]:
    import google.generativeai as genai

    genai.configure(api_key=settings.gemini_api_key.strip())
    model = genai.GenerativeModel(settings.gemini_model, system_instruction=system)
    resp = model.generate_content(
        user,
        generation_config=genai.GenerationConfig(max_output_tokens=max_out),
    )
    text = _extract_gemini_text(resp)
    usage: dict = {}
    um = getattr(resp, "usage_metadata", None)
    if um is not None:
        usage = {
            "prompt_token_count": getattr(um, "prompt_token_count", None),
            "candidates_token_count": getattr(um, "candidates_token_count", None),
            "total_token_count": getattr(um, "total_token_count", None),
        }
    out_t = int(usage.get("candidates_token_count") or _est_tokens(text))
    return text, out_t, usage, resp


def _ollama_parse_usage(data: dict) -> tuple[int | None, int | None]:
    """Ollama /api/generate: prompt_eval_count, eval_count khi có."""
    pi = data.get("prompt_eval_count")
    eo = data.get("eval_count")
    try:
        p = int(pi) if pi is not None else None
    except (TypeError, ValueError):
        p = None
    try:
        c = int(eo) if eo is not None else None
    except (TypeError, ValueError):
        c = None
    return p, c


def _ollama_generate_once(settings: "Settings", system: str, user: str, max_out: int) -> tuple[str, int, tuple[int | None, int | None]]:
    url = f"{settings.ollama_base_url.rstrip('/')}/api/generate"
    payload = {
        "model": settings.ollama_model,
        "prompt": f"{system}\n\n{user}",
        "stream": False,
        "options": {"num_predict": max_out},
    }
    with httpx.Client(timeout=120.0) as client:
        r = client.post(url, json=payload)
        r.raise_for_status()
        data = r.json()
    text = str(data.get("response", "")).strip()
    pt, ct = _ollama_parse_usage(data if isinstance(data, dict) else {})
    return text, _est_tokens(text), (pt, ct)


def _ollama_generate(settings: "Settings", system: str, user: str, max_out: int) -> tuple[str, int, tuple[int | None, int | None]]:
    retries = max(0, int(settings.ollama_retry_count))
    last_exc: BaseException | None = None
    for attempt in range(retries + 1):
        try:
            return _ollama_generate_once(settings, system, user, max_out)
        except (httpx.ConnectError, httpx.ReadTimeout, httpx.TimeoutException) as e:
            last_exc = e
            if attempt >= retries:
                raise
    assert last_exc is not None
    raise last_exc


def generate_primary_then_backup(
    settings: "Settings",
    *,
    system: str,
    user: str,
    max_out: int,
) -> LLMOutcome:
    """
    Gemini trước (có GEMINI_API_KEY), sau đó Ollama nếu:
    - Gemini lỗi (quota, rate limit, timeout, API…)
    - Response rỗng / bị chặn prompt / safety
    Không có API key → chỉ Ollama (nếu OLLAMA_BACKUP_ENABLED).
    """
    gemini_note = "no_gemini_key"
    if settings.gemini_api_key.strip():
        gemini_note = "gemini_skipped"
        try:
            text, out_t, usage, raw_resp = _gemini_generate(settings, system, user, max_out)
            if text.strip():
                pt = usage.get("prompt_token_count")
                ct = usage.get("candidates_token_count")
                tt = usage.get("total_token_count")
                try:
                    pti = int(pt) if pt is not None else None
                except (TypeError, ValueError):
                    pti = None
                try:
                    cti = int(ct) if ct is not None else None
                except (TypeError, ValueError):
                    cti = None
                try:
                    tti = int(tt) if tt is not None else None
                except (TypeError, ValueError):
                    tti = None
                return LLMOutcome(
                    text=text,
                    out_tokens_est=out_t,
                    provider="gemini",
                    detail="ok",
                    prompt_tokens=pti,
                    completion_tokens=cti,
                    total_tokens=tti,
                )
            gemini_note = _gemini_fallback_note(None, raw_resp)
        except BaseException as e:  # noqa: BLE001 — chủ đích fallback sang Ollama
            gemini_note = _gemini_fallback_note(e, None)

    if not bool(settings.ollama_backup_enabled):
        return LLMOutcome(
            text="",
            out_tokens_est=0,
            provider="none",
            detail=f"ollama_backup_disabled;{gemini_note}",
        )

    try:
        text, out_t, (opt, oct_) = _ollama_generate(settings, system, user, max_out)
        if text:
            return LLMOutcome(
                text=text,
                out_tokens_est=out_t,
                provider="ollama",
                detail=f"backup_after_{gemini_note}",
                prompt_tokens=opt,
                completion_tokens=oct_,
                total_tokens=(opt + oct_) if opt is not None and oct_ is not None else None,
            )
    except BaseException as e:  # noqa: BLE001
        return LLMOutcome(
            text="",
            out_tokens_est=0,
            provider="none",
            detail=f"ollama_failed:{type(e).__name__};{gemini_note}",
        )

    return LLMOutcome(text="", out_tokens_est=0, provider="none", detail=f"ollama_empty;{gemini_note}")
