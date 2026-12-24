"""Document upload & metadata API routes (strictly scoped to authenticated customer)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.authentication.auth_service import require_customer
from backend.database.connection import get_db
from backend.services.document_service import save_and_record_upload

router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.post("/upload")
async def upload_document(
    file: UploadFile = File(...),
    document_type: str = Form(...),
    application_id: str | None = Form(default=None),
    user: dict = Depends(require_customer),
    db: Session = Depends(get_db),
):
    return await save_and_record_upload(db, user, file, document_type, application_id)


@router.get("")
def list_documents(
    user: dict = Depends(require_customer),
    db: Session = Depends(get_db),
):
    cid = user["customer_id"]
    existing = db.execute(
        text(
            "SELECT cd.document_id, dt.document_name, cd.document_reference_number, cd.file_name, "
            "cd.issue_date, cd.expiry_date, cd.verification_status "
            "FROM customer_documents cd JOIN document_types dt ON cd.document_type_id = dt.document_type_id "
            "WHERE cd.customer_id = :cid AND cd.is_active = TRUE ORDER BY dt.document_name"
        ),
        {"cid": cid},
    ).fetchall()
    uploaded = db.execute(
        text(
            "SELECT document_id, document_type, original_filename, upload_status, verification_status, "
            "uploaded_at, verification_notes FROM uploaded_documents WHERE customer_id = :cid ORDER BY uploaded_at DESC"
        ),
        {"cid": cid},
    ).fetchall()
    return {
        "customer_id": cid,
        "existing_documents": [dict(r._mapping) for r in existing],
        "uploaded_documents": [
            {**dict(r._mapping), "uploaded_at": r.uploaded_at.isoformat() if r.uploaded_at else None}
            for r in uploaded
        ],
    }


@router.get("/{document_id}/status")
def get_document_status(
    document_id: str,
    user: dict = Depends(require_customer),
    db: Session = Depends(get_db),
):
    cid = user["customer_id"]
    row = db.execute(
        text(
            "SELECT document_id, document_type, upload_status, verification_status, verification_notes, uploaded_at "
            "FROM uploaded_documents WHERE document_id = :did AND customer_id = :cid"
        ),
        {"did": document_id, "cid": cid},
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Document not found.")
    return {**dict(row._mapping), "uploaded_at": row.uploaded_at.isoformat() if row.uploaded_at else None}
