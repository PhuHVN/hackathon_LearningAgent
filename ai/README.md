# LearingAgent — Marketing RAG (Logistics)

Mã nguồn bám `de.md` (**chỉ Track C — Marketing**): RAG cục bộ (Chroma + embedding), tách KB **chính sách** vs **marketing swamp**, bảng CSV mẫu (campaign / voucher / feedback), **Gemini** + backup **Ollama**, ledger chi phí + dashboard.

## Vai trò từng thành phần

| Thành phần | Vai trò |
|------------|---------|
| `rag/pipeline.py` | **RAGStore**: hai collection Chroma; một lần embed query khi gộp nguồn. |
| `rag/router.py` | Chọn collection theo `kb_focus` hoặc **auto** (từ khóa, ưu tiên marketing). |
| `llm/gateway.py` | **Gemini** trước, **Ollama** backup. |
| `tracks/marketing.py` | CSV mẫu + luật nghiệp vụ marketing trong prompt. |
| `agent/orchestrator.py` | Ghép RAG + CSV + LLM + cost. |
| `cost/ledger.py` | SQLite: chi phí theo component / gom báo cáo. |
| `security/paths.py` | Giới hạn ingest trong `ALLOWED_INGEST_ROOTS`. |
| `main.py` | API `/v1/chat` (chỉ phạm vi marketing), cost, dashboard. |

## Chạy nhanh (Windows)

```powershell
cd path/to/LearingAgent
py -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
$env:PYTHONPATH="src"
python scripts/ingest.py --kb company_policies --roots chinh_sach_cong_ty\chinh_sach_cong_ty data\policies
python scripts/ingest.py --kb marketing_swamp --roots MARKETING_DataSwamp_VN\MARKETING
uvicorn learing_agent.main:app --reload --app-dir src
```

- Chat: `POST http://127.0.0.1:8000/v1/chat` — body ví dụ: `{"message":"ROI TikTok campaign?","kb_focus":"auto"}`
- Chi phí: `GET /v1/cost/daily`, `/v1/cost/top-components`, `/v1/cost/summary?group_by=session_id`
- Dashboard: `GET /v1/cost/dashboard`

## Tests

```powershell
$env:PYTHONPATH="src"
pytest -q
```

Chi tiết: `instruction.md`.
