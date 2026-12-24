"""Ingest existing policy PDFs into persistent ChromaDB using PyMuPDF + Sentence Transformers."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import chromadb
import fitz  # PyMuPDF
from sqlalchemy import text

from backend.config import BASE_DIR, VECTOR_STORE_PATH
from backend.database.connection import db_session
from backend.rag.embeddings import embed_texts

POLICY_COLLECTION_NAME = "loan_policies"


def get_chroma_client() -> chromadb.PersistentClient:
    VECTOR_STORE_PATH.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(VECTOR_STORE_PATH))


def _chunk_page_text(page_text: str, chunk_size: int = 700, overlap: int = 120) -> list[tuple[str, str]]:
    """Split cleaned page text into meaningful overlapping chunks with detected section heading."""
    cleaned = re.sub(r"[ \t]+", " ", page_text).strip()
    if not cleaned:
        return []
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    chunks: list[tuple[str, str]] = []
    cur_section = "General"
    buf = ""
    for ln in lines:
        if re.match(r"^\d+[a-z]?\.?\s+[A-Z]", ln) and len(ln) < 90:
            cur_section = ln
        candidate = f"{buf}\n{ln}".strip() if buf else ln
        if len(candidate) >= chunk_size and buf:
            chunks.append((cur_section, buf))
            buf = (buf[-overlap:] + "\n" + ln).strip()
        else:
            buf = candidate
    if buf:
        chunks.append((cur_section, buf))
    return chunks


def ingest_policies(force: bool = False) -> dict[str, Any]:
    client = get_chroma_client()
    existing_cols = [c.name for c in client.list_collections()]
    if POLICY_COLLECTION_NAME in existing_cols and not force:
        col = client.get_collection(POLICY_COLLECTION_NAME)
        if col.count() > 0:
            return {"status": "ALREADY_INGESTED", "collection": POLICY_COLLECTION_NAME, "chunks": col.count()}

    if POLICY_COLLECTION_NAME in existing_cols and force:
        client.delete_collection(POLICY_COLLECTION_NAME)

    col = client.get_or_create_collection(name=POLICY_COLLECTION_NAME, metadata={"hnsw:space": "cosine"})

    with db_session() as db:
        policies = db.execute(
            text(
                "SELECT policy_id, policy_name, loan_type, policy_version, file_path, effective_from, effective_until "
                "FROM policy_documents WHERE is_active = TRUE"
            )
        ).fetchall()

    ids, docs, metas = [], [], []
    ingested_files = []
    for p in policies:
        pdf_path = (BASE_DIR / p.file_path).resolve()
        if not pdf_path.exists():
            continue
        ingested_files.append(p.file_path)
        pdf = fitz.open(str(pdf_path))
        for page_idx, page in enumerate(pdf, start=1):
            raw = page.get_text("text")
            for c_idx, (section, chunk_text) in enumerate(_chunk_page_text(raw), start=1):
                ids.append(f"{p.policy_id}_p{page_idx}_c{c_idx}")
                docs.append(chunk_text)
                metas.append(
                    {
                        "policy_id": p.policy_id,
                        "policy_name": p.policy_name,
                        "loan_type": p.loan_type,
                        "version": p.policy_version,
                        "effective_date": str(p.effective_from),
                        "expiry_date": str(p.effective_until or ""),
                        "page_number": page_idx,
                        "section": section,
                        "source_file": p.file_path,
                    }
                )
        pdf.close()

    if docs:
        embeddings = embed_texts(docs)
        col.add(ids=ids, documents=docs, metadatas=metas, embeddings=embeddings)

    return {
        "status": "INGESTED",
        "collection": POLICY_COLLECTION_NAME,
        "files_processed": ingested_files,
        "chunks_stored": len(docs),
    }


if __name__ == "__main__":
    print(ingest_policies(force=True))
