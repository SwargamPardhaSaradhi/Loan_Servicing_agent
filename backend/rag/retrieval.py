"""Persistent ChromaDB retrieval for loan policies with live sub-step callbacks."""

from __future__ import annotations

import time
from typing import Any, Callable

from backend.config import EMBEDDING_MODEL
from backend.rag.embeddings import embed_texts
from backend.rag.ingestion import POLICY_COLLECTION_NAME, get_chroma_client, ingest_policies


def retrieve_policy_passages(
    query: str,
    loan_type: str | None = None,
    top_k: int = 4,
    on_step: Callable[[str, str, int | None], None] | None = None,
) -> dict[str, Any]:
    """Query ChromaDB policy collection, emitting live sub-step progress & timings."""
    try:
        t0 = time.perf_counter()
        if on_step:
            on_step("Opening ChromaDB", "Connecting to ./vector_store persistent client", None)
        client = get_chroma_client()
        existing = [c.name for c in client.list_collections()]
        if POLICY_COLLECTION_NAME not in existing:
            if on_step:
                on_step("Ingesting Policies", "Collection missing — chunking & ingesting policy PDFs", None)
            ingest_policies(force=False)
        col = client.get_collection(POLICY_COLLECTION_NAME)
        if col.count() == 0:
            ingest_policies(force=True)
            col = client.get_collection(POLICY_COLLECTION_NAME)
        ms_db = int((time.perf_counter() - t0) * 1000)
        if on_step:
            on_step("ChromaDB Ready", f"Collection '{POLICY_COLLECTION_NAME}' loaded ({col.count()} chunks)", ms_db)

        t1 = time.perf_counter()
        if on_step:
            on_step("Embedding Query", f"Encoding with SentenceTransformer ({EMBEDDING_MODEL})", None)
        query_vec = embed_texts([query])
        ms_emb = int((time.perf_counter() - t1) * 1000)
        if on_step:
            on_step("Query Embedded", f"Vector generated ({len(query_vec[0])} dims) using {EMBEDDING_MODEL}", ms_emb)

        t2 = time.perf_counter()
        where_filter = {"loan_type": loan_type.upper()} if loan_type and loan_type.upper() in ("PERSONAL", "VEHICLE", "HOME") else None
        if on_step:
            on_step("Vector Search", f"Cosine similarity top-{top_k} (filter: {loan_type or 'ALL'})", None)
        res = col.query(
            query_embeddings=query_vec,
            n_results=top_k,
            where=where_filter,
            include=["documents", "metadatas", "distances"],
        )
        ms_q = int((time.perf_counter() - t2) * 1000)

        passages = []
        docs = res.get("documents", [[]])[0]
        metas = res.get("metadatas", [[]])[0]
        dists = res.get("distances", [[]])[0]
        for doc_txt, meta, dist in zip(docs, metas, dists):
            similarity = round(max(0.0, 1.0 - float(dist)), 4)
            passages.append(
                {
                    "text": doc_txt,
                    "similarity_score": similarity,
                    "policy_id": meta.get("policy_id"),
                    "policy_name": meta.get("policy_name"),
                    "loan_type": meta.get("loan_type"),
                    "version": meta.get("version"),
                    "effective_date": meta.get("effective_date"),
                    "expiry_date": meta.get("expiry_date"),
                    "page_number": meta.get("page_number"),
                    "section": meta.get("section"),
                    "source_file": meta.get("source_file"),
                }
            )
        if on_step:
            on_step("Passages Ranked", f"Found {len(passages)} matching policy passage(s)", ms_q)

        return {
            "status": "OK",
            "collection": POLICY_COLLECTION_NAME,
            "query": query,
            "loan_type_filter": loan_type,
            "total_passages": len(passages),
            "passages": passages,
        }
    except Exception as exc:
        return {
            "status": "RETRIEVAL_ERROR",
            "error": str(exc),
            "total_passages": 0,
            "passages": [],
        }
