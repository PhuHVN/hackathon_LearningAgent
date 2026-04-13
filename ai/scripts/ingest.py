"""
Ingest vào Chroma — mỗi KB một collection (tách chính sách / marketing).

  set PYTHONPATH=src
  python scripts/ingest.py --kb company_policies --roots chinh_sach_cong_ty\\chinh_sach_cong_ty
  python scripts/ingest.py --kb marketing_swamp --roots MARKETING_DataSwamp_VN\\MARKETING
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from learing_agent.config import get_settings
from learing_agent.rag.kb import KB_COMPANY_POLICIES, KB_MARKETING_SWAMP
from learing_agent.rag.pipeline import RAGStore, chunk_csv_by_rows, chunk_text, load_documents_from_roots

KB_ARG_TO_COLLECTION = {
    "company_policies": KB_COMPANY_POLICIES,
    "marketing_swamp": KB_MARKETING_SWAMP,
}


def main() -> None:
    # Windows console (cp1252): tránh UnicodeEncodeError khi in tiếng Việt / ký tự đặc biệt
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="Ingest vào một collection KB.")
    parser.add_argument(
        "--kb",
        required=True,
        choices=sorted(KB_ARG_TO_COLLECTION.keys()),
        help="company_policies = chính sách công ty; marketing_swamp = MARKETING swamp",
    )
    parser.add_argument("--roots", nargs="+", help="Một hoặc nhiều thư mục (relative DATA_ROOT hoặc absolute)")
    parser.add_argument(
        "--no-ocr",
        action="store_true",
        help="Không xử lý ảnh (PNG/JPG/…). Mặc định: OCR → text nếu OCR_ENABLED và đã cài Tesseract.",
    )
    args = parser.parse_args()
    if not args.roots:
        parser.error("Cần --roots <thư_mục> [...]")

    settings = get_settings()
    roots = [
        (settings.data_root / r).resolve() if not Path(r).is_absolute() else Path(r).resolve() for r in args.roots
    ]
    allowed = settings.ingest_roots()

    def _is_under(p: Path, bases: list[Path]) -> bool:
        pr = p.resolve()
        for b in bases:
            try:
                pr.relative_to(b.resolve())
                return True
            except ValueError:
                continue
        return False

    for r in roots:
        if not _is_under(r, allowed):
            raise SystemExit(f"Từ chối: {r} nằm ngoài ALLOWED_INGEST_ROOTS / DATA_ROOT")

    collection = KB_ARG_TO_COLLECTION[args.kb]
    ocr_on = bool(settings.ocr_enabled) and not args.no_ocr
    load_stats: dict[str, int] = {}
    docs = load_documents_from_roots(
        roots,
        ocr_enabled=ocr_on,
        ocr_lang=settings.ocr_lang,
        ocr_tesseract_cmd=settings.ocr_tesseract_cmd,
        stats=load_stats,
    )
    store = RAGStore(settings.chroma_path, settings.embed_model_name)
    chunks: list[tuple[str, str, dict]] = []
    for d in docs:
        is_csv = d.source_id.lower().endswith(".csv")
        if is_csv:
            parts = chunk_csv_by_rows(
                d.text,
                rows_per_chunk=settings.csv_rows_per_chunk,
                overlap_rows=settings.csv_overlap_rows,
            )
        else:
            parts = chunk_text(d.text, size=settings.chunk_size, overlap=settings.chunk_overlap)
        if not parts:
            continue
        chunk_total = len(parts)
        for i, ch in enumerate(parts):
            h = hashlib.sha256(f"{collection}:{d.source_id}:{i}:{ch[:80]}".encode("utf-8")).hexdigest()[:20]
            cid = f"{collection}::{d.source_id}::{i}::{h}"
            meta = {
                "source": d.source_id,
                "kb": collection,
                "chunk_index": i,
                "chunk_total": chunk_total,
            }
            if is_csv:
                meta["chunk_kind"] = "csv_rows"
                meta["merge_strip_chars_from_next"] = 0
            elif getattr(d, "kind", "text") == "ocr_image":
                meta["chunk_kind"] = "ocr_image"
            chunks.append((cid, ch, meta))
    n = store.upsert_chunks(collection, chunks)
    print(f"Collection={collection} (arg --kb={args.kb})")
    print(f"Ingested chunks: {n} (from {len(docs)} files)")
    if load_stats.get("roots_missing"):
        print(f"⚠ Cảnh báo: {load_stats['roots_missing']} đường dẫn --roots không tồn tại (kiểm tra DATA_ROOT và đường dẫn).")
    if ocr_on and load_stats.get("image_files_seen", 0) > 0:
        skipped = load_stats.get("image_skipped_empty_ocr", 0)
        if skipped:
            print(
                f"⚠ OCR: {load_stats['image_files_seen']} file ảnh, {skipped} bỏ qua vì OCR rỗng "
                f"(cài Tesseract + PATH, hoặc OCR_TESSERACT_CMD; pip install Pillow pytesseract). "
                f"GET /v1/health/ocr khi API chạy để kiểm tra."
            )
        else:
            print(f"OCR: đã nhận text từ {load_stats['image_files_seen']} file ảnh.")


if __name__ == "__main__":
    main()
