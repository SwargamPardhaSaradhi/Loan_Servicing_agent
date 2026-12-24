"""
Agent 3 — Payment & Policy Agent
Retrieves authoritative policy evidence from persistent ChromaDB (ingested from
the 3 existing policy PDFs via PyMuPDF + Sentence Transformers) and checks
customer document verification status without mixing customer collections.
"""

from __future__ import annotations

import time
from typing import Any

from backend.rag.retrieval import retrieve_policy_passages


def run_payment_policy_agent(
    query: str,
    loan_type: str | None = None,
    customer_documents: list[dict[str, Any]] | None = None,
    uploaded_documents: list[dict[str, Any]] | None = None,
    on_step=None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    rag_result = retrieve_policy_passages(query=query, loan_type=loan_type, top_k=4, on_step=on_step)

    if on_step:
        on_step("Auditing Documents", f"Checking {len(customer_documents or [])} existing + {len(uploaded_documents or [])} uploaded doc(s)", None)

    doc_findings: list[dict[str, Any]] = []
    for d in customer_documents or []:
        status = d.get("verification_status", "")
        note = (
            "identity verification unavailable - test document"
            if status == "TEST_ONLY_UNVERIFIED"
            else f"Metadata status: {status}"
        )
        doc_findings.append(
            {
                "document_name": d.get("document_name"),
                "verification_status": status,
                "note": note,
            }
        )
    for u in uploaded_documents or []:
        doc_findings.append(
            {
                "document_name": u.get("document_type"),
                "verification_status": u.get("verification_status"),
                "note": u.get("verification_notes") or "Uploaded via chatbot; pending verification.",
            }
        )

    policies_accessed = sorted(
        {
            f"{p['policy_id']} v{p['version']} ({p['source_file']})"
            for p in rag_result.get("passages", [])
            if p.get("policy_id")
        }
    )

    duration_ms = int((time.perf_counter() - t0) * 1000)
    return {
        "agent": "Payment & Policy Agent (Agent 3)",
        "query": query,
        "loan_type_filter": loan_type,
        "vector_store": "ChromaDB (persistent: ./vector_store)",
        "collection": rag_result.get("collection", "loan_policies"),
        "retrieval_status": rag_result.get("status"),
        "policies_accessed": policies_accessed,
        "passages": rag_result.get("passages", []),
        "document_verification_findings": doc_findings,
        "error": rag_result.get("error"),
        "duration_ms": duration_ms,
    }
