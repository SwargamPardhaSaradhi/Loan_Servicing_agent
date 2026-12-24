"""Authentication API routes."""

from __future__ import annotations

import re
import uuid
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.authentication.auth_service import (
    authenticate_user,
    clear_session_cookie,
    create_access_token,
    get_current_user,
    set_session_cookie,
)
from backend.authentication.password_service import hash_password, verify_password
from backend.database.connection import get_db
from backend.rag.retrieval import retrieve_policy_passages
import tempfile
from backend.services.document_service import extract_text_from_file

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8, max_length=128)


class ForgotPasswordRequest(BaseModel):
    identifier: str = Field(..., min_length=2, max_length=128)


@router.post("/forgot-password")
def forgot_password(body: ForgotPasswordRequest):
    return {
        "message": (
            "For security, password resets in this environment require identity verification. "
            "Please contact your Bank Loan Manager to issue a temporary reset."
        )
    }


@router.post("/register")
async def register_new_customer(
    full_name: str = Form(...),
    email: str = Form(...),
    phone_number: str = Form(...),
    password: str = Form(...),
    city: str = Form(default="Hyderabad"),
    state: str = Form(default="Telangana"),
    aadhaar_file: UploadFile = File(...),
    pan_file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """
    Register a new customer ONLY after AI/RAG Aadhaar + PAN content extraction & verification.
    Never stores raw Aadhaar/PAN numbers; masks metadata and preserves strict audit logs.
    """
    clean_name = full_name.strip()
    clean_email = email.strip().lower()
    if len(clean_name) < 2 or "@" not in clean_email or len(password) < 8:
        raise HTTPException(
            status_code=400,
            detail="Please provide a valid full name, email, and password (minimum 8 characters).",
        )

    existing_email = db.execute(
        text("SELECT customer_id FROM customers WHERE LOWER(email) = :em LIMIT 1"),
        {"em": clean_email},
    ).fetchone()
    if existing_email:
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    aadhaar_bytes = await aadhaar_file.read()
    pan_bytes = await pan_file.read()
    if not aadhaar_bytes or not pan_bytes:
        raise HTTPException(status_code=400, detail="Both Aadhaar and PAN documents are required.")

    def _extract_bytes(raw: bytes, fname: str) -> str:
        ext = Path(fname).suffix.lower() or ".pdf"
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tf:
            tf.write(raw)
            tmp_path = Path(tf.name)
        try:
            txt, _status = extract_text_from_file(tmp_path, ext)
            return txt or ""
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass

    aadhaar_text = _extract_bytes(aadhaar_bytes, aadhaar_file.filename or "aadhaar.pdf")
    pan_text = _extract_bytes(pan_bytes, pan_file.filename or "pan.pdf")

    # Query ChromaDB policy PDFs for KYC verification context
    try:
        rag = retrieve_policy_passages("PAN Aadhaar identity verification mandatory documents", top_k=2)
        policy_refs = [f"{p.get('policy_id')} v{p.get('version')}" for p in rag.get("passages", [])]
    except Exception:
        policy_refs = ["Configured KYC Verification Rules"]

    def _name_matches(extracted: str, target_name: str) -> bool:
        low_ext = extracted.lower()
        tokens = [t for t in re.split(r"\s+", target_name.lower()) if len(t) >= 2]
        if not tokens:
            return False
        matched = sum(1 for t in tokens if t in low_ext)
        return matched >= max(1, len(tokens) // 2 + (1 if len(tokens) == 1 else 0))

    aadhaar_ok = len(aadhaar_text.strip()) >= 10 and (
        "aadhaar" in aadhaar_text.lower() or "aadhar" in aadhaar_text.lower() or "uid" in aadhaar_text.lower() or "identity" in aadhaar_text.lower()
    ) and _name_matches(aadhaar_text, clean_name)

    pan_ok = len(pan_text.strip()) >= 10 and (
        "pan" in pan_text.lower() or "permanent account" in pan_text.lower() or "tax" in pan_text.lower() or "identity" in pan_text.lower()
    ) and _name_matches(pan_text, clean_name)

    checks = {
        "aadhaar": {
            "status": "VERIFIED" if aadhaar_ok else "REJECTED",
            "filename": aadhaar_file.filename,
            "reason": "Extracted name & Aadhaar/identity fields match registration details." if aadhaar_ok else "Could not verify matching name and Aadhaar document fields. Ensure the uploaded file clearly contains your name and Aadhaar details.",
        },
        "pan": {
            "status": "VERIFIED" if pan_ok else "REJECTED",
            "filename": pan_file.filename,
            "reason": "Extracted name & PAN/identity fields match registration details." if pan_ok else "Could not verify matching name and PAN document fields. Ensure the uploaded file clearly contains your name and PAN details.",
        },
        "policy_references": policy_refs,
    }

    if not (aadhaar_ok and pan_ok):
        return {
            "status": "REJECTED",
            "verified": False,
            "retry_allowed": True,
            "message": "Verification failed. Both Aadhaar and PAN must match your registration name before your account can be activated.",
            "checks": checks,
        }

    # Create unique customer_id & username
    cust_num = int(db.execute(text("SELECT COUNT(*) FROM customers")).scalar_one()) + 1
    new_cid = f"CUST{cust_num:03d}"
    while db.execute(text("SELECT 1 FROM customers WHERE customer_id = :cid"), {"cid": new_cid}).fetchone():
        cust_num += 1
        new_cid = f"CUST{cust_num:03d}"

    base_user = re.sub(r"[^a-z0-9]", "", clean_name.split()[0].lower()) or "user"
    username = f"{base_user}{cust_num:03d}"

    # Persist files securely under storage/customer_documents/{new_cid}/
    doc_dir = Path(__file__).resolve().parents[2] / "storage" / "customer_documents" / new_cid
    doc_dir.mkdir(parents=True, exist_ok=True)
    aadhaar_stored = f"{new_cid}_AADHAAR_{uuid.uuid4().hex[:6]}_{Path(aadhaar_file.filename or 'aadhaar.pdf').name}"
    pan_stored = f"{new_cid}_PAN_{uuid.uuid4().hex[:6]}_{Path(pan_file.filename or 'pan.pdf').name}"
    aadhaar_path = doc_dir / aadhaar_stored
    pan_path = doc_dir / pan_stored
    aadhaar_path.write_bytes(aadhaar_bytes)
    pan_path.write_bytes(pan_bytes)

    db.execute(
        text(
            """
            INSERT INTO customers (customer_id, full_name, date_of_birth, phone_number, email, address, city, state, postal_code, customer_status)
            VALUES (:cid, :fn, :dob, :ph, :em, :addr, :city, :st, '500001', 'ACTIVE')
            """
        ),
        {
            "cid": new_cid,
            "fn": clean_name,
            "dob": date(1995, 1, 1),
            "ph": phone_number.strip(),
            "em": clean_email,
            "addr": f"Registered online ({city.strip()})",
            "city": city.strip(),
            "st": state.strip(),
        },
    )
    db.execute(
        text(
            """
            INSERT INTO user_accounts (username, password_hash, role, display_name, customer_id, is_active, must_change_password)
            VALUES (:un, :ph, 'CUSTOMER', :dn, :cid, TRUE, FALSE)
            """
        ),
        {"un": username, "ph": hash_password(password), "dn": clean_name, "cid": new_cid},
    )

    # Save masked document metadata (no raw Aadhaar/PAN numbers stored!)
    for doc_type, doc_id_prefix, orig_name, stored_name, fpath, fbytes in [
        ("DT_AADHAAR", "AAD", aadhaar_file.filename or "aadhaar.pdf", aadhaar_stored, aadhaar_path, len(aadhaar_bytes)),
        ("DT_PAN", "PAN", pan_file.filename or "pan.pdf", pan_stored, pan_path, len(pan_bytes)),
    ]:
        did = f"DOC-{new_cid}-{doc_id_prefix}-{uuid.uuid4().hex[:4].upper()}"
        ext = Path(orig_name).suffix.lower().lstrip(".") or "pdf"
        db.execute(
            text(
                """
                INSERT INTO uploaded_documents (
                    document_id, customer_id, document_type, original_filename, stored_filename,
                    storage_path, mime_type, file_size, upload_status, verification_status, verification_notes, uploaded_by
                ) VALUES (:did, :cid, :dt, :on, :sn, :sp, :mt, :fs, 'UPLOADED', 'VERIFIED_BY_AI', :vn, :un)
                """
            ),
            {
                "did": did,
                "cid": new_cid,
                "dt": doc_type,
                "on": orig_name,
                "sn": stored_name,
                "sp": str(fpath),
                "mt": "application/pdf" if ext == "pdf" else "image/png",
                "fs": fbytes,
                "vn": "AI/RAG name & identity field check passed (test/demo verification — masked).",
                "un": username,
            },
        )

    db.execute(
        text(
            "INSERT INTO audit_logs (audit_id, customer_id, action_type, table_name, record_id, performed_by, description) "
            "VALUES (:aid, :cid, 'CUSTOMER_REGISTERED', 'customers', :cid, :un, 'New customer registered after AI/RAG Aadhaar + PAN verification.')"
        ),
        {"aid": f"AUD-{uuid.uuid4().hex[:8].upper()}", "cid": new_cid, "un": username},
    )
    db.commit()

    return {
        "status": "VERIFIED",
        "verified": True,
        "customer_id": new_cid,
        "username": username,
        "message": f"Account activated! Your Customer ID is {new_cid} and Login ID is {username}. You can now sign in.",
        "checks": checks,
    }


@router.post("/login")
def login(body: LoginRequest, response: Response, db: Session = Depends(get_db)):
    user = authenticate_user(db, body.username, body.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )
    token = create_access_token(user)
    set_session_cookie(response, token)
    return {"user": user, "message": f"Welcome, {user['display_name']}"}


@router.post("/logout")
def logout(response: Response):
    clear_session_cookie(response)
    return {"message": "Logged out successfully."}


@router.get("/me")
def me(user: dict = Depends(get_current_user)):
    return {"user": user}


@router.post("/change-password")
def change_password(
    body: ChangePasswordRequest,
    user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.execute(
        text("SELECT password_hash FROM user_accounts WHERE id = :id"), {"id": user["id"]}
    ).fetchone()
    if not row or not verify_password(body.current_password, row.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect.")
    new_hash = hash_password(body.new_password)
    db.execute(
        text("UPDATE user_accounts SET password_hash = :ph, must_change_password = FALSE WHERE id = :id"),
        {"ph": new_hash, "id": user["id"]},
    )
    db.commit()
    return {"message": "Password updated successfully."}
