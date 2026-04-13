from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_dotenv() -> Path:
    """Tìm file .env đi lên từ package (không phụ thuộc cwd khi chạy uvicorn/IDE)."""
    here = Path(__file__).resolve().parent
    for _ in range(10):
        candidate = here / ".env"
        if candidate.is_file():
            return candidate
        parent = here.parent
        if parent == here:
            break
        here = parent
    return Path(__file__).resolve().parents[2] / ".env"


_DOTENV = _find_dotenv()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        **(
            {"env_file": str(_DOTENV), "env_file_encoding": "utf-8"}
            if _DOTENV.is_file()
            else {}
        ),
        extra="ignore",
    )

    app_env: str = "development"
    # CORS: "*" = mọi origin (dev). FE khác port: http://localhost:5173,http://127.0.0.1:5173
    cors_allow_origins: str = "*"
    data_root: Path = Field(default_factory=lambda: Path(__file__).resolve().parents[2])

    chroma_path: Path = Field(default_factory=lambda: Path(__file__).resolve().parents[2] / "var" / "chroma")
    cost_db_path: Path = Field(default_factory=lambda: Path(__file__).resolve().parents[2] / "var" / "cost.db")

    # Gemini (LLM chính)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"

    # Ollama (backup khi Gemini lỗi / quota / hết token / response rỗng)
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.2"
    ollama_backup_enabled: bool = True
    ollama_retry_count: int = 1

    # Giới hạn token đầu ra LLM (Gemini + Ollama num_predict). Quá thấp → câu trả lời cắt giữa chừng.
    llm_max_output_tokens: int = 4096

    embed_model_name: str = "sentence-transformers/all-MiniLM-L6-v2"
    # Số chunk semantic ban đầu; tăng → recall tốt hơn (chi phí embed query không đổi).
    rag_top_k: int = 35
    # Khi compare_mode bật: dùng k này cho retrieval (thường > rag_top_k để đủ nguồn đối chiếu).
    rag_top_k_compare: int = 45
    # Sau retrieval: lấy thêm chunk cùng `source` với các hit (tránh thiếu giữa file). Cần ingest có chunk_index.
    rag_expand_full_source: bool = True
    # Khi expand: tối đa chunk **mỗi file** (0 = không giới hạn, ưu tiên độ chính xác; 10–20 = tiết kiệm token).
    rag_max_chunks_per_source: int = 0
    # Giới hạn tổng ký tự RAG đưa vào prompt (~80k ≈ 20k tokens). Giảm nếu dùng Ollama context nhỏ.
    rag_max_context_chars: int = 80_000

    # Trường `text` trong `citations` của API: 0 = trả về **full** nội dung chunk (không cắt 280 ký tự).
    # Đặt > 0 nếu muốn giới hạn kích thước JSON response (vd. 20000).
    citation_text_max_chars: int = 0

    # Non-CSV: chunk theo ký tự (sau khi đổi cần ingest lại).
    chunk_size: int = 2200
    chunk_overlap: int = 200
    # CSV: chunk theo số dòng dữ liệu (header lặp mỗi chunk). Giảm cắt giữa ô → trả lời bảng chính xác hơn.
    csv_rows_per_chunk: int = 25
    csv_overlap_rows: int = 2

    # Bảng mẫu data/sample (structured_context): số dòng tối đa mỗi bảng khi lọc theo query.
    structured_max_rows: int = 15

    # OCR (ảnh trong ingest): cần cài Tesseract trên máy. Xem .env.example.
    ocr_enabled: bool = True
    # Ngôn ngữ Tesseract: eng, hoặc vie+eng nếu đã cài gói vie.
    ocr_lang: str = "eng"
    # Windows: đường dẫn tesseract.exe nếu không có trong PATH (vd. C:\\Program Files\\Tesseract-OCR\\tesseract.exe)
    ocr_tesseract_cmd: str = ""

    # Chi phí LLM (ước tính). Ưu tiên giá theo **1 triệu token** (mặt bằng gần Gemini API / gói đơn giản 1–2 USD/1M).
    # Nếu cả hai = 0, dùng usd_per_1k_* (legacy: USD / 1 nghìn token).
    usd_per_1m_input_tokens: float = 0.0
    usd_per_1m_output_tokens: float = 0.0
    usd_per_1k_input_tokens: float = 0.0
    usd_per_1k_output_tokens: float = 0.0
    usd_per_1m_embed_dims: float = 0.0
    usd_per_retrieval_call: float = 0.0

    daily_budget_usd: float = 0.0
    # Hiển thị trên dashboard token (giống “usage vs limit”); 0 = không vạch giới hạn
    daily_token_limit: int = 0

    allowed_ingest_roots: str = ""

    def ingest_roots(self) -> list[Path]:
        """Đường dẫn tương đối trong ALLOWED_INGEST_ROOTS được resolve theo DATA_ROOT (không theo cwd)."""
        base = self.data_root.resolve()
        if not self.allowed_ingest_roots.strip():
            return [base]
        out: list[Path] = []
        for raw in self.allowed_ingest_roots.split(","):
            p = raw.strip()
            if not p:
                continue
            path = Path(p)
            out.append(path.resolve() if path.is_absolute() else (base / path).resolve())
        return out

    def llm_pricing_uses_1m_tokens(self) -> bool:
        """Đặt ít nhất một giá /1M → ghi USD trên token_prompt/token_completion (không trùng llm_*_est)."""
        return self.usd_per_1m_input_tokens > 0 or self.usd_per_1m_output_tokens > 0

    def ledger_unit_usd_token_prompt(self) -> float:
        """USD / token cho component token_prompt khi bật chế độ 1M (fallback /1k từng phía nếu phía đó chưa set /1M)."""
        if not self.llm_pricing_uses_1m_tokens():
            return 0.0
        if self.usd_per_1m_input_tokens > 0:
            return float(self.usd_per_1m_input_tokens) / 1_000_000.0
        return float(self.usd_per_1k_input_tokens) / 1000.0

    def ledger_unit_usd_token_completion(self) -> float:
        if not self.llm_pricing_uses_1m_tokens():
            return 0.0
        if self.usd_per_1m_output_tokens > 0:
            return float(self.usd_per_1m_output_tokens) / 1_000_000.0
        return float(self.usd_per_1k_output_tokens) / 1000.0

    def ledger_unit_usd_llm_input_est(self) -> float:
        """Legacy: USD trên llm_input_tokens_est. Chế độ 1M: 0 (tránh double-count với token_prompt)."""
        if self.llm_pricing_uses_1m_tokens():
            return 0.0
        return float(self.usd_per_1k_input_tokens) / 1000.0

    def ledger_unit_usd_llm_output_est(self) -> float:
        if self.llm_pricing_uses_1m_tokens():
            return 0.0
        return float(self.usd_per_1k_output_tokens) / 1000.0

    def cors_origins_list(self) -> list[str]:
        s = (self.cors_allow_origins or "").strip()
        if not s or s == "*":
            return ["*"]
        return [x.strip() for x in s.split(",") if x.strip()]


def get_settings() -> Settings:
    return Settings()
