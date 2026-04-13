from __future__ import annotations

import re
import warnings
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable

if TYPE_CHECKING:
    from learing_agent.config import Settings

from docx import Document as DocxDocument

from learing_agent.security.paths import assert_path_allowed

# Đuôi file ảnh — sau OCR chuyển thành text rồi chunk/embed như .txt
_IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".tif"}
)
_DEFAULT_TEXT_EXTENSIONS: frozenset[str] = frozenset({".md", ".txt", ".csv", ".html", ".docx"})


class LoadedDoc:
    __slots__ = ("source_id", "text", "kind")

    def __init__(self, source_id: str, text: str, *, kind: str = "text") -> None:
        self.source_id = source_id
        self.text = text
        self.kind = kind  # "text" | "ocr_image"


def chunk_text(text: str, *, size: int, overlap: int) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    chunks: list[str] = []
    i = 0
    while i < len(text):
        chunks.append(text[i : i + size])
        i += max(size - overlap, 1)
    return chunks


def chunk_csv_by_rows(text: str, *, rows_per_chunk: int, overlap_rows: int) -> list[str]:
    """Chunk CSV theo dòng dữ liệu; lặp header mỗi chunk. Tránh cắt giữa ô như chunk_text theo ký tự."""
    raw = text.strip()
    if not raw:
        return []
    lines = raw.splitlines()
    if len(lines) <= 1:
        return [raw]
    header = lines[0]
    data = lines[1:]
    rpc = max(1, rows_per_chunk)
    ov = max(0, min(overlap_rows, rpc - 1))
    step = max(1, rpc - ov)
    chunks: list[str] = []
    start = 0
    while start < len(data):
        end = min(start + rpc, len(data))
        chunks.append("\n".join([header, *data[start:end]]))
        if end >= len(data):
            break
        start += step
    return chunks


def _read_text_file(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _read_docx(path: Path) -> str:
    doc = DocxDocument(str(path))
    return "\n".join(p.text for p in doc.paragraphs if p.text.strip())


_OCR_WARNED_TESSERACT_FAIL = False


def _warn_tesseract_once(path: Path, exc: BaseException) -> None:
    global _OCR_WARNED_TESSERACT_FAIL
    if _OCR_WARNED_TESSERACT_FAIL:
        return
    _OCR_WARNED_TESSERACT_FAIL = True
    warnings.warn(
        f"OCR: Tesseract không chạy được (vd. {path.name}: {exc}). "
        "Cài Tesseract, thêm PATH hoặc OCR_TESSERACT_CMD; GET /v1/health/ocr.",
        stacklevel=2,
    )


def read_image_ocr(
    path: Path,
    *,
    lang: str = "eng",
    tesseract_cmd: str = "",
) -> str:
    """
    OCR ảnh → chuỗi text (đưa vào RAG giống file .txt).
    Cần: pip install pillow pytesseract + **Tesseract OCR** trên máy (không phải pip).
    """
    try:
        import pytesseract
        from PIL import Image
    except ImportError:
        warnings.warn(
            "OCR: thiếu Pillow/pytesseract. Chạy: pip install Pillow pytesseract",
            stacklevel=2,
        )
        return ""
    cmd = (tesseract_cmd or "").strip()
    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd
    try:
        im = Image.open(path)
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
    except OSError:
        return ""

    def _run(lg: str) -> str:
        return pytesseract.image_to_string(im, lang=lg).strip()

    try:
        return _run(lang)
    except Exception as e1:
        if lang and lang != "eng":
            try:
                return _run("eng")
            except Exception as e2:
                _warn_tesseract_once(path, e2)
                return ""
        _warn_tesseract_once(path, e1)
        return ""


def ocr_health_probe(settings: "Settings") -> dict[str, Any]:
    """Kiểm tra Pillow/pytesseract và binary Tesseract (cần cho ingest ảnh)."""
    out: dict[str, Any] = {
        "ocr_enabled_config": bool(settings.ocr_enabled),
        "ocr_lang": settings.ocr_lang,
        "pillow_pytesseract_import_ok": False,
        "tesseract_binary_ok": False,
        "tesseract_version": None,
        "hint": "",
    }
    try:
        import pytesseract
        from PIL import Image  # noqa: F401
    except ImportError:
        out["hint"] = "Chạy: pip install Pillow pytesseract"
        return out
    out["pillow_pytesseract_import_ok"] = True
    cmd = (settings.ocr_tesseract_cmd or "").strip()
    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd
    try:
        ver = pytesseract.get_tesseract_version()
        out["tesseract_binary_ok"] = True
        out["tesseract_version"] = str(ver)
    except Exception as e:
        out["hint"] = (
            "Cài Tesseract OCR (Windows: winget install UB-Mannheim.TesseractOCR) "
            "hoặc đặt OCR_TESSERACT_CMD=đường_dẫn\\tesseract.exe"
        )
        out["error_detail"] = str(e)
    return out


def load_documents_from_roots(
    roots: list[Path],
    *,
    extensions: set[str] | None = None,
    ocr_enabled: bool = True,
    ocr_lang: str = "eng",
    ocr_tesseract_cmd: str = "",
    stats: dict[str, int] | None = None,
) -> list[LoadedDoc]:
    """
    Nạp tài liệu: .md/.txt/.csv/.html/.docx như cũ; ảnh (.png, .jpg, …) → OCR thành text nếu `ocr_enabled`.
    Nếu truyền `stats`, sẽ cộng: roots_missing, image_files_seen, image_skipped_empty_ocr, image_skipped_ocr_disabled.
    """

    def _bump(key: str, n: int = 1) -> None:
        if stats is not None:
            stats[key] = stats.get(key, 0) + n

    if extensions is not None:
        ext = extensions
    else:
        ext = set(_DEFAULT_TEXT_EXTENSIONS)
        if ocr_enabled:
            ext |= set(_IMAGE_EXTENSIONS)

    out: list[LoadedDoc] = []
    for root in roots:
        root = root.resolve()
        if not root.exists():
            _bump("roots_missing")
            continue
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            suf = path.suffix.lower()
            if suf not in ext:
                continue
            safe = assert_path_allowed(path, roots)
            rel = str(safe.relative_to(root))
            try:
                if suf == ".docx":
                    body = _read_docx(safe)
                    kind: str = "text"
                elif suf in _IMAGE_EXTENSIONS:
                    if not ocr_enabled:
                        _bump("image_skipped_ocr_disabled")
                        continue
                    _bump("image_files_seen")
                    raw_ocr = read_image_ocr(
                        safe,
                        lang=ocr_lang,
                        tesseract_cmd=ocr_tesseract_cmd,
                    ).strip()
                    if not raw_ocr:
                        _bump("image_skipped_empty_ocr")
                        continue
                    body = f"[OCR_IMAGE source={rel}]\n{raw_ocr}"
                    kind = "ocr_image"
                else:
                    body = _read_text_file(safe)
                    kind = "text"
            except OSError:
                continue
            body = body.strip()
            if not body:
                continue
            out.append(LoadedDoc(rel, body, kind=kind))
    return out


class RAGStore:
    """Một embedding model + Chroma; nhiều collection (KB tách: chính sách / marketing)."""

    def __init__(self, persist_dir: Path, embed_model_name: str) -> None:
        import chromadb
        from chromadb.config import Settings as ChromaSettings
        from sentence_transformers import SentenceTransformer

        persist_dir.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(
            path=str(persist_dir),
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        self._model = SentenceTransformer(embed_model_name)
        self._collections: dict[str, Any] = {}

    def _collection(self, name: str):
        if name not in self._collections:
            self._collections[name] = self._client.get_or_create_collection(
                name=name,
                metadata={"hnsw:space": "cosine"},
            )
        return self._collections[name]

    def upsert_chunks(self, collection_name: str, chunks: Iterable[tuple[str, str, dict]]) -> int:
        col = self._collection(collection_name)
        ids: list[str] = []
        docs: list[str] = []
        metas: list[dict] = []
        for cid, text, meta in chunks:
            ids.append(cid)
            docs.append(text)
            metas.append(meta)
        if not ids:
            return 0
        embs = self._model.encode(docs, normalize_embeddings=True).tolist()
        col.upsert(ids=ids, documents=docs, metadatas=metas, embeddings=embs)
        return len(ids)

    def embed_query(self, text: str) -> list[float]:
        return self._model.encode([text], normalize_embeddings=True).tolist()[0]

    def query_with_embedding(self, collection_name: str, embedding: list[float], k: int) -> list[dict]:
        col = self._collection(collection_name)
        res = col.query(
            query_embeddings=[embedding],
            n_results=k,
            include=["documents", "metadatas", "distances"],
        )
        hits: list[dict] = []
        for i in range(len(res["ids"][0])):
            hits.append(
                {
                    "id": res["ids"][0][i],
                    "text": (res["documents"] or [[None]])[0][i],
                    "metadata": (res["metadatas"] or [[{}]])[0][i],
                    "distance": (res["distances"] or [[None]])[0][i],
                    "kb": collection_name,
                }
            )
        return hits

    def query(self, collection_name: str, text: str, k: int) -> list[dict]:
        emb = self.embed_query(text)
        return self.query_with_embedding(collection_name, emb, k)

    def query_merge(self, collection_names: list[str], text: str, k_total: int) -> list[dict]:
        if not collection_names:
            return []
        emb = self.embed_query(text)
        if len(collection_names) == 1:
            try:
                return self.query_with_embedding(collection_names[0], emb, k_total)
            except Exception:
                return []
        per = max(1, k_total // len(collection_names))
        merged: list[dict] = []
        for name in collection_names:
            try:
                hits = self.query_with_embedding(name, emb, per)
            except Exception:
                hits = []
            merged.extend(hits)

        def sort_key(h: dict) -> float:
            d = h.get("distance")
            if d is None:
                return 1e9
            return float(d)

        merged.sort(key=sort_key)
        return merged[:k_total]

    def fetch_all_chunks_for_sources(
        self,
        collection_name: str,
        sources: set[str],
        *,
        max_chunks_per_source: int = 0,
    ) -> list[dict]:
        """Lấy chunk đã index theo `source`. `max_chunks_per_source` > 0 giới hạn mỗi file (lấy chunk đầu)."""
        if not sources:
            return []
        col = self._collection(collection_name)
        combined_ids: list[str] = []
        combined_docs: list[str | None] = []
        combined_metas: list[dict] = []
        for src in sources:
            try:
                r = col.get(where={"source": src}, include=["documents", "metadatas"])
            except Exception:
                continue
            ids = r.get("ids") or []
            docs = r.get("documents") or []
            metas = r.get("metadatas") or []
            entries: list[tuple[str, str | None, dict]] = []
            for j, cid in enumerate(ids):
                entries.append((cid, docs[j] if j < len(docs) else None, metas[j] if j < len(metas) else {}))
            entries.sort(key=lambda e: _chunk_sort_val(e[2]))
            if max_chunks_per_source > 0:
                entries = entries[:max_chunks_per_source]
            for cid, doc, meta in entries:
                combined_ids.append(cid)
                combined_docs.append(doc)
                combined_metas.append(meta)

        seen: set[str] = set()
        hits: list[dict] = []
        for i, cid in enumerate(combined_ids):
            if cid in seen:
                continue
            seen.add(cid)
            hits.append(
                {
                    "id": cid,
                    "text": combined_docs[i] if i < len(combined_docs) else None,
                    "metadata": combined_metas[i] if i < len(combined_metas) else {},
                    "distance": None,
                    "kb": collection_name,
                }
            )

        hits.sort(key=lambda h: _chunk_sort_key(h))
        return hits


def _chunk_sort_val(meta: dict) -> int:
    idx = meta.get("chunk_index")
    try:
        return int(idx) if idx is not None else 0
    except (TypeError, ValueError):
        return 0


def _chunk_sort_key(h: dict) -> tuple[str, int]:
    m = h.get("metadata") or {}
    return (str(m.get("source", "")), _chunk_sort_val(m))


def merge_adjacent_chunks(hits: list[dict], overlap: int) -> list[dict]:
    """Ghép chunk kề nhau (cùng source, chunk_index liên tiếp). Số ký tự cắt đầu chunk sau: metadata `merge_strip_chars_from_next` hoặc `overlap` (chunk theo ký tự). CSV theo dòng: đặt merge_strip_chars_from_next=0."""
    if not hits:
        return hits

    sorted_hits = sorted(hits, key=_chunk_sort_key)
    merged: list[dict] = []

    for h in sorted_hits:
        m = h.get("metadata") or {}
        src = str(m.get("source", ""))
        idx = _chunk_sort_val(m)
        text = h.get("text") or ""

        if not merged:
            merged.append({**h, "text": text, "_src": src, "_idx": idx})
            continue

        prev = merged[-1]
        if prev["_src"] == src and idx == prev["_idx"] + 1 and text:
            strip_next = m.get("merge_strip_chars_from_next")
            if strip_next is None:
                strip_next = overlap
            else:
                strip_next = int(strip_next)
            trimmed = text[strip_next:] if len(text) > strip_next else text
            merged[-1] = {
                **prev,
                "text": prev["text"] + trimmed,
                "_idx": idx,
                "metadata": {
                    **(prev.get("metadata") or {}),
                    "chunk_index": (prev.get("metadata") or {}).get("chunk_index"),
                    "chunk_total": m.get("chunk_total"),
                    "_merged_to_idx": idx,
                },
            }
        else:
            merged.append({**h, "text": text, "_src": src, "_idx": idx})

    for h in merged:
        h.pop("_src", None)
        h.pop("_idx", None)
    return merged


def trim_hits_by_max_chars(hits: list[dict], max_chars: int) -> list[dict]:
    """Giữ chunk theo thứ tự cho đến khi đủ tổng độ dài; chunk cuối có thể cắt bớt."""
    if max_chars <= 0 or not hits:
        return hits
    out: list[dict] = []
    total = 0
    for h in hits:
        t = h.get("text") or ""
        if total >= max_chars:
            break
        if total + len(t) <= max_chars:
            out.append(h)
            total += len(t)
        else:
            remain = max_chars - total
            if remain > 80:
                h2 = {**h, "text": (t[:remain] + "\n[...đã cắt theo RAG_MAX_CONTEXT_CHARS]")}
                out.append(h2)
            break
    return out if out else [hits[0]]
