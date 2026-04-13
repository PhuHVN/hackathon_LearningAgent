"""
Liệt kê file nguồn (metadata `source`) đã có trong Chroma — kiểm tra ảnh (.png/.jpg) đã ingest/OCR chưa.

  set PYTHONPATH=src
  python scripts/list_kb_sources.py --kb marketing_swamp
  python scripts/list_kb_sources.py --kb company_policies --limit 5000
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from learing_agent.config import get_settings
from learing_agent.rag.kb import KB_COMPANY_POLICIES, KB_MARKETING_SWAMP

KB_ARG = {
    "company_policies": KB_COMPANY_POLICIES,
    "marketing_swamp": KB_MARKETING_SWAMP,
}

_IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".tif"}


def main() -> None:
    p = argparse.ArgumentParser(description="Thống kê source trong collection Chroma.")
    p.add_argument("--kb", required=True, choices=sorted(KB_ARG.keys()))
    p.add_argument("--limit", type=int, default=8000, help="Giới hạn số bản ghi quét (metadata)")
    args = p.parse_args()

    settings = get_settings()
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    client = chromadb.PersistentClient(
        path=str(settings.chroma_path),
        settings=ChromaSettings(anonymized_telemetry=False),
    )
    name = KB_ARG[args.kb]
    try:
        col = client.get_collection(name)
    except Exception as e:
        raise SystemExit(f"Không mở được collection '{name}': {e}") from e

    r = col.get(include=["metadatas"], limit=max(1, args.limit))
    metas = r.get("metadatas") or []
    sources: list[str] = []
    for m in metas:
        if not m:
            continue
        s = m.get("source")
        if s is not None:
            sources.append(str(s))

    uniq = sorted(set(sources))
    by_ext = Counter(Path(s).suffix.lower() or "(no ext)" for s in uniq)

    print(f"Collection: {name}  (chunks scanned: {len(metas)}, unique sources: {len(uniq)})")
    print("--- Count by file extension (unique source paths) ---")
    for ext, n in by_ext.most_common():
        print(f"  {ext}: {n}")

    img = [s for s in uniq if Path(s).suffix.lower() in _IMAGE]
    print(f"--- Image files (unique): {len(img)} ---")
    for s in img[:40]:
        print(f"  {s}")
    if len(img) > 40:
        print(f"  ... và {len(img) - 40} file khác")

    ocr_chunks = sum(1 for m in metas if (m or {}).get("chunk_kind") == "ocr_image")
    print(f"--- Chunks with chunk_kind=ocr_image: {ocr_chunks} ---")


if __name__ == "__main__":
    main()
