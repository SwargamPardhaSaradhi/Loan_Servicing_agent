"""Customer Dashboard & Bank Manager Overview API routes (strict RBAC + live MySQL)."""

from __future__ import annotations

from pathlib import Path

import uuid
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.authentication.auth_service import require_customer
from backend.database.connection import get_db

router = APIRouter(prefix="/api", tags=["dashboard"])


class UpdateProfileRequest(BaseModel):
    phone_number: str | None = Field(default=None, max_length=32)
    email: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=80)
    state: str | None = Field(default=None, max_length=80)
    postal_code: str | None = Field(default=None, max_length=20)


@router.patch("/dashboard/profile")
def update_customer_profile(
    body: UpdateProfileRequest,
    user: dict = Depends(require_customer),
    db: Session = Depends(get_db),
):
    """Allow the authenticated customer to update their own contact details (never affects another customer)."""
    cid = user["customer_id"]
    updates: dict[str, str] = {}
    for field in ("phone_number", "email", "address", "city", "state", "postal_code"):
        val = getattr(body, field)
        if val is not None and val.strip():
            updates[field] = val.strip()

    if not updates:
        raise HTTPException(status_code=400, detail="No valid fields provided to update.")

    if "email" in updates and "@" not in updates["email"]:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")

    set_clause = ", ".join(f"{k} = :{k}" for k in updates)
    params = {**updates, "cid": cid}
    db.execute(text(f"UPDATE customers SET {set_clause} WHERE customer_id = :cid"), params)
    db.execute(
        text(
            "INSERT INTO audit_logs (audit_id, customer_id, action_type, table_name, record_id, performed_by, description) "
            "VALUES (:aid, :cid, 'PROFILE_UPDATED', 'customers', :cid, :by, :descr)"
        ),
        {
            "aid": f"AUD-{uuid.uuid4().hex[:8].upper()}",
            "cid": cid,
            "by": user["username"],
            "descr": f"Customer updated profile fields: {', '.join(updates.keys())}",
        },
    )
    db.commit()
    return {"message": "Profile updated successfully.", "updated_fields": list(updates.keys())}


@router.get("/dashboard/summary")
def get_customer_dashboard_summary(
    user: dict = Depends(require_customer),
    db: Session = Depends(get_db),
):
    """Return complete, isolated dashboard data for the authenticated customer."""
    cid = user["customer_id"]

    cust = db.execute(
        text(
            "SELECT customer_id, full_name, date_of_birth, phone_number, email, address, city, state, postal_code, customer_status "
            "FROM customers WHERE customer_id = :cid"
        ),
        {"cid": cid},
    ).fetchone()
    if not cust:
        raise HTTPException(status_code=404, detail="Customer profile not found.")

    emp = db.execute(
        text(
            "SELECT employment_type, employer_name, monthly_income, employment_start_date, work_experience_years, salary_credit_day, employment_status "
            "FROM customer_employment WHERE customer_id = :cid ORDER BY (employment_status = 'ACTIVE') DESC, employment_start_date DESC LIMIT 1"
        ),
        {"cid": cid},
    ).fetchone()

    credit_rows = db.execute(
        text(
            "SELECT credit_score, credit_bureau, assessment_date, report_reference "
            "FROM credit_assessments WHERE customer_id = :cid ORDER BY assessment_date DESC LIMIT 3"
        ),
        {"cid": cid},
    ).fetchall()
    latest_score = int(credit_rows[0].credit_score) if credit_rows else None
    prev_score = int(credit_rows[1].credit_score) if len(credit_rows) > 1 else None
    score_trend = "IMPROVING" if (latest_score and prev_score and latest_score > prev_score) else (
        "DECLINING" if (latest_score and prev_score and latest_score < prev_score) else "STABLE"
    )

    loans_rows = db.execute(
        text(
            "SELECT loan_id, application_id, loan_type, principal_amount, interest_rate, tenure_months, "
            "emi_amount, outstanding_balance, loan_start_date, maturity_date, loan_status "
            "FROM loans WHERE customer_id = :cid ORDER BY loan_start_date DESC"
        ),
        {"cid": cid},
    ).fetchall()
    loans = [
        {
            "loan_id": r.loan_id,
            "application_id": r.application_id,
            "loan_type": r.loan_type,
            "principal_amount": float(r.principal_amount),
            "interest_rate": float(r.interest_rate),
            "tenure_months": int(r.tenure_months),
            "emi_amount": float(r.emi_amount),
            "outstanding_balance": float(r.outstanding_balance),
            "loan_start_date": r.loan_start_date.isoformat() if r.loan_start_date else None,
            "maturity_date": r.maturity_date.isoformat() if r.maturity_date else None,
            "loan_status": r.loan_status,
        }
        for r in loans_rows
    ]
    active_loans = [l for l in loans if l["loan_status"] == "ACTIVE"]
    total_principal = sum(l["principal_amount"] for l in active_loans)
    total_outstanding = sum(l["outstanding_balance"] for l in active_loans)
    repaid_pct = round(((total_principal - total_outstanding) / total_principal) * 100, 1) if total_principal > 0 else 0.0

    # Repayment schedule
    sched_rows = db.execute(
        text(
            "SELECT rs.schedule_id, rs.loan_id, rs.installment_number, rs.due_date, rs.principal_due, "
            "rs.interest_due, rs.total_due, rs.amount_paid, rs.payment_status, rs.paid_date "
            "FROM repayment_schedule rs JOIN loans l ON rs.loan_id = l.loan_id "
            "WHERE l.customer_id = :cid ORDER BY rs.due_date ASC LIMIT 60"
        ),
        {"cid": cid},
    ).fetchall()
    schedule = [
        {
            "schedule_id": r.schedule_id,
            "loan_id": r.loan_id,
            "installment_number": int(r.installment_number),
            "due_date": r.due_date.isoformat() if r.due_date else None,
            "principal_due": float(r.principal_due),
            "interest_due": float(r.interest_due),
            "total_due": float(r.total_due),
            "amount_paid": float(r.amount_paid),
            "payment_status": r.payment_status,
            "paid_date": r.paid_date.isoformat() if r.paid_date else None,
        }
        for r in sched_rows
    ]
    overdue_items = [s for s in schedule if s["payment_status"] == "OVERDUE"]
    upcoming = [s for s in schedule if s["payment_status"] in ("PENDING", "PARTIALLY_PAID", "OVERDUE")]
    next_due = upcoming[0] if upcoming else None

    # Payments
    pay_rows = db.execute(
        text(
            "SELECT lp.payment_id, lp.loan_id, lp.payment_date, lp.payment_amount, lp.payment_method, "
            "lp.payment_status, lp.payment_reference, lp.failure_reason "
            "FROM loan_payments lp JOIN loans l ON lp.loan_id = l.loan_id "
            "WHERE l.customer_id = :cid ORDER BY lp.payment_date DESC LIMIT 25"
        ),
        {"cid": cid},
    ).fetchall()
    payments = [
        {
            "payment_id": r.payment_id,
            "loan_id": r.loan_id,
            "payment_date": r.payment_date.isoformat() if r.payment_date else None,
            "payment_amount": float(r.payment_amount),
            "payment_method": r.payment_method,
            "payment_status": r.payment_status,
            "payment_reference": r.payment_reference,
            "failure_reason": r.failure_reason,
        }
        for r in pay_rows
    ]

    # Loan transactions
    tx_rows = db.execute(
        text(
            "SELECT lt.transaction_id, lt.loan_id, lt.transaction_type, lt.amount, lt.transaction_date, "
            "lt.reference_number, lt.transaction_status, lt.description "
            "FROM loan_transactions lt JOIN loans l ON lt.loan_id = l.loan_id "
            "WHERE l.customer_id = :cid ORDER BY lt.transaction_date DESC LIMIT 25"
        ),
        {"cid": cid},
    ).fetchall()
    transactions = [
        {
            "transaction_id": r.transaction_id,
            "loan_id": r.loan_id,
            "transaction_type": r.transaction_type,
            "amount": float(r.amount),
            "transaction_date": r.transaction_date.isoformat() if r.transaction_date else None,
            "reference_number": r.reference_number,
            "transaction_status": r.transaction_status,
            "description": r.description,
        }
        for r in tx_rows
    ]

    # Loan applications
    app_rows = db.execute(
        text(
            "SELECT application_id, loan_type, requested_amount, requested_tenure_months, application_date, "
            "application_status, purpose, decision_date, rejection_reason "
            "FROM loan_applications WHERE customer_id = :cid ORDER BY application_date DESC"
        ),
        {"cid": cid},
    ).fetchall()
    applications = [
        {
            "application_id": r.application_id,
            "loan_type": r.loan_type,
            "requested_amount": float(r.requested_amount),
            "requested_tenure_months": int(r.requested_tenure_months),
            "application_date": r.application_date.isoformat() if r.application_date else None,
            "application_status": r.application_status,
            "purpose": r.purpose,
            "decision_date": r.decision_date.isoformat() if r.decision_date else None,
            "rejection_reason": r.rejection_reason,
        }
        for r in app_rows
    ]

    # Notifications
    notif_rows = db.execute(
        text(
            "SELECT id, notification_type, message, related_request_id, read_status, created_at "
            "FROM customer_notifications WHERE customer_id = :cid ORDER BY created_at DESC LIMIT 10"
        ),
        {"cid": cid},
    ).fetchall()
    notifications = [
        {
            "id": r.id,
            "notification_type": r.notification_type,
            "message": r.message,
            "reference_id": r.related_request_id,
            "is_read": bool(r.read_status),
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in notif_rows
    ]

    # Document counts
    doc_cnt = db.execute(
        text("SELECT COUNT(*) FROM customer_documents WHERE customer_id = :cid AND is_active = TRUE"),
        {"cid": cid},
    ).scalar_one()
    up_cnt = db.execute(
        text("SELECT COUNT(*) FROM uploaded_documents WHERE customer_id = :cid"),
        {"cid": cid},
    ).scalar_one()

    return {
        "profile": {
            "customer_id": cust.customer_id,
            "full_name": cust.full_name,
            "date_of_birth": cust.date_of_birth.isoformat() if cust.date_of_birth else None,
            "phone_number": cust.phone_number,
            "email": cust.email,
            "address": cust.address,
            "city": cust.city,
            "state": cust.state,
            "postal_code": cust.postal_code,
            "customer_status": cust.customer_status,
        },
        "employment": {
            "employment_type": emp.employment_type,
            "employer_name": emp.employer_name,
            "monthly_income": float(emp.monthly_income),
            "work_experience_years": float(emp.work_experience_years) if emp.work_experience_years is not None else 0,
            "salary_credit_day": emp.salary_credit_day,
            "employment_status": emp.employment_status,
        } if emp else None,
        "credit": {
            "latest_score": latest_score,
            "previous_score": prev_score,
            "trend": score_trend,
            "bureau": credit_rows[0].credit_bureau if credit_rows else None,
            "assessment_date": credit_rows[0].assessment_date.isoformat() if credit_rows and credit_rows[0].assessment_date else None,
        },
        "kpis": {
            "total_loan_amount": total_principal,
            "total_outstanding": total_outstanding,
            "repaid_pct": max(0.0, min(100.0, repaid_pct)),
            "active_loans_count": len(active_loans),
            "next_emi_amount": float(next_due["total_due"]) if next_due else 0.0,
            "next_emi_due_date": next_due["due_date"] if next_due else None,
            "overdue_count": len(overdue_items),
            "payment_status": "OVERDUE" if overdue_items else ("ON_TRACK" if active_loans else "NO_ACTIVE_LOAN"),
            "documents_count": int(doc_cnt) + int(up_cnt),
        },
        "loans": loans,
        "schedule": schedule,
        "payments": payments,
        "transactions": transactions,
        "applications": applications,
        "notifications": notifications,
    }


@router.get("/documents/{document_id}/download")
def download_customer_own_document(
    document_id: str,
    inline: bool = False,
    user: dict = Depends(require_customer),
    db: Session = Depends(get_db),
):
    """Securely preview/download a document strictly belonging to the authenticated customer."""
    cid = user["customer_id"]

    row = db.execute(
        text(
            "SELECT file_name, file_path, file_extension FROM customer_documents "
            "WHERE document_id = :did AND customer_id = :cid AND is_active = TRUE"
        ),
        {"did": document_id, "cid": cid},
    ).fetchone()
    if row and row.file_path:
        p = Path(row.file_path)
        if not p.is_absolute():
            p = Path(__file__).resolve().parents[2] / p
        if p.is_file():
            ext = (row.file_extension or p.suffix).lower().lstrip(".")
            mt = "application/pdf" if ext == "pdf" else ("image/png" if ext == "png" else "image/jpeg")
            disp = "inline" if inline else "attachment"
            return Response(
                content=p.read_bytes(),
                media_type=mt,
                headers={"Content-Disposition": f'{disp}; filename="{row.file_name}"'},
            )

    up = db.execute(
        text(
            "SELECT original_filename, storage_path, mime_type FROM uploaded_documents "
            "WHERE document_id = :did AND customer_id = :cid"
        ),
        {"did": document_id, "cid": cid},
    ).fetchone()
    if up and up.storage_path:
        p = Path(up.storage_path)
        if p.is_file():
            disp = "inline" if inline else "attachment"
            return Response(
                content=p.read_bytes(),
                media_type=up.mime_type or "application/octet-stream",
                headers={"Content-Disposition": f'{disp}; filename="{up.original_filename}"'},
            )

    raise HTTPException(status_code=404, detail="Document file not found or access denied.")
