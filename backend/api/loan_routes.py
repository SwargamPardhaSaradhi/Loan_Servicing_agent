"""Loan application & existing-loan servicing request API routes."""

from __future__ import annotations

import json
import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.authentication.auth_service import require_customer
from backend.database.connection import get_db
from backend.services.approval_service import create_approval_request
from backend.services.emi_calculator import calculate_emi_modification
from backend.services.report_pdf_service import build_customer_dossier, save_dossier_pdf
from backend.services.underwriting_service import run_strict_underwriting

router = APIRouter(prefix="/api", tags=["loans"])


class CreateLoanApplicationRequest(BaseModel):
    loan_type: str = Field(..., pattern="^[A-Z0-9_]{2,40}$")
    requested_amount: float = Field(..., gt=0)
    requested_tenure_months: int = Field(..., ge=6, le=360)
    purpose: str | None = "Customer loan request via chatbot"


class CreateServicingRequest(BaseModel):
    loan_id: str
    request_type: str = Field(default="EMI_INCREASE")
    proposed_emi: float = Field(..., gt=0)


@router.post("/loan-applications")
def create_loan_application(
    body: CreateLoanApplicationRequest,
    user: dict = Depends(require_customer),
    db: Session = Depends(get_db),
):
    cid = user["customer_id"]
    uw = run_strict_underwriting(db, cid, body.loan_type, body.requested_amount, body.requested_tenure_months)

    # Backend enforcement: NEVER allow an INELIGIBLE application to enter PENDING_DOCUMENTS or APPROVED
    app_id = f"APP-NEW-{uuid.uuid4().hex[:6].upper()}"
    if uw["assessment_status"] == "INELIGIBLE":
        app_status = "REJECTED"
    elif uw["assessment_status"] == "CONDITIONALLY_ELIGIBLE":
        app_status = "PENDING_DOCUMENTS"
    else:
        app_status = "UNDER_REVIEW"

    rej_reason = (
        "; ".join(f"{c['rule']}: {c['actual']} (req {c['required']})" for c in uw["failed_conditions"])[:250]
        if uw["failed_conditions"]
        else None
    )

    db.execute(
        text(
            """
            INSERT INTO loan_applications (
                application_id, customer_id, loan_type, requested_amount,
                requested_tenure_months, application_date, application_status, purpose, rejection_reason
            ) VALUES (:aid, :cid, :lt, :amt, :ten, :dt, :st, :purp, :rej)
            """
        ),
        {
            "aid": app_id,
            "cid": cid,
            "lt": body.loan_type,
            "amt": body.requested_amount,
            "ten": body.requested_tenure_months,
            "dt": date.today(),
            "st": app_status,
            "purp": body.purpose,
            "rej": rej_reason,
        },
    )
    db.commit()

    approval = None
    if uw["assessment_status"] in ("ELIGIBLE_FOR_FORMAL_REVIEW", "HIGH_RISK_MANUAL_REVIEW"):
        dossier = build_customer_dossier(
            db=db,
            customer_id=cid,
            loan_type=body.loan_type,
            requested_amount=body.requested_amount,
            requested_tenure_months=body.requested_tenure_months,
            application_id=app_id,
        )
        pdf_filename = f"{app_id}_{cid}_Dossier.pdf"
        pdf_path = save_dossier_pdf(dossier, pdf_filename)
        rec = dossier["narrative_rationale"][:495]
        approval = create_approval_request(
            db=db,
            customer_id=cid,
            request_type="NEW_LOAN",
            requested_change=f"New {body.loan_type} Loan: ₹{body.requested_amount:,.2f} for {body.requested_tenure_months}m",
            proposed_values={
                "loan_type": body.loan_type,
                "requested_amount": body.requested_amount,
                "requested_tenure_months": body.requested_tenure_months,
                "estimated_emi": uw["estimated_emi"],
            },
            evidence_reference={
                "assessment_status": uw["assessment_status"],
                "rationale_points": dossier["rationale_points"],
                "narrative_rationale": dossier["narrative_rationale"],
                "pdf_filename": pdf_filename,
                "pdf_path": pdf_path,
                "checks": uw["checks"],
                "risk_flags": uw["risk_flags"],
                "failed_conditions": uw["failed_conditions"],
                "repayment_history_summary": uw["repayment_history_summary"],
                "credit_investigation": uw["credit_investigation"],
                "income_history_count": len(dossier["income_history"]),
                "payment_history_count": len(dossier["payment_history"]),
                "customer_documents": dossier["customer_documents"],
                "uploaded_documents": dossier["uploaded_documents"],
                "missing_documents": uw["missing_documents"],
                "document_completeness": uw["document_completeness"],
                "identity_verification": uw["identity_verification"],
                "policy_clauses": [
                    {
                        "policy_id": p.get("policy_id"),
                        "version": p.get("version"),
                        "page_number": p.get("page_number"),
                        "section": p.get("section"),
                        "excerpt": (p.get("text") or "")[:360],
                    }
                    for p in dossier.get("policy_clauses", [])[:4]
                ],
                "policy_references": uw["policy_references"],
            },
            calculation_reference={
                "estimated_emi": uw["estimated_emi"],
                "debt_to_income_ratio": uw["debt_to_income_ratio"],
                "repayment_capacity": uw["repayment_capacity"],
            },
            agent_recommendation=rec,
            application_id=app_id,
            idempotency_key=f"IDEM-{app_id}",
        )

    return {
        "application_id": app_id,
        "application_status": app_status,
        "underwriting": uw,
        "eligibility": uw,
        "approval_request": approval,
        "message": (
            f"Application {app_id} declined at pre-screen (INELIGIBLE)."
            if app_status == "REJECTED"
            else (
                f"Application {app_id} created and sent to Bank Manager ({approval['approval_request_id']})."
                if approval
                else f"Application {app_id} created in PENDING_DOCUMENTS status."
            )
        ),
    }


@router.get("/loan-applications")
def list_loan_applications(user: dict = Depends(require_customer), db: Session = Depends(get_db)):
    rows = db.execute(
        text(
            "SELECT application_id, loan_type, requested_amount, requested_tenure_months, application_date, "
            "application_status, purpose, decision_date, rejection_reason "
            "FROM loan_applications WHERE customer_id = :cid ORDER BY application_date DESC"
        ),
        {"cid": user["customer_id"]},
    ).fetchall()
    return {"applications": [dict(r._mapping) for r in rows]}


@router.get("/loan-applications/{application_id}")
def get_loan_application(
    application_id: str,
    user: dict = Depends(require_customer),
    db: Session = Depends(get_db),
):
    row = db.execute(
        text("SELECT * FROM loan_applications WHERE application_id = :aid AND customer_id = :cid"),
        {"aid": application_id, "cid": user["customer_id"]},
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Application not found.")
    return {"application": dict(row._mapping)}


@router.post("/servicing-requests")
def create_servicing_request(
    body: CreateServicingRequest,
    user: dict = Depends(require_customer),
    db: Session = Depends(get_db),
):
    cid = user["customer_id"]
    loan = db.execute(
        text("SELECT * FROM loans WHERE loan_id = :lid AND customer_id = :cid AND loan_status = 'ACTIVE'"),
        {"lid": body.loan_id, "cid": cid},
    ).fetchone()
    if not loan:
        raise HTTPException(status_code=404, detail="Active loan not found.")

    rem = db.execute(
        text("SELECT COUNT(*) FROM repayment_schedule WHERE loan_id = :lid AND payment_status IN ('PENDING', 'OVERDUE', 'PARTIALLY_PAID')"),
        {"lid": body.loan_id},
    ).scalar_one()

    calc = calculate_emi_modification(
        float(loan.outstanding_balance),
        float(loan.interest_rate),
        float(loan.emi_amount),
        int(rem or loan.tenure_months),
        body.proposed_emi,
    )
    sr_id = f"SR-{uuid.uuid4().hex[:8].upper()}"
    db.execute(
        text(
            """
            INSERT INTO servicing_requests (
                request_id, customer_id, loan_id, request_type,
                current_values, proposed_values, estimated_impact, request_status
            ) VALUES (:rid, :cid, :lid, :rt, :cv, :pv, :ei, 'PENDING_MANAGER_APPROVAL')
            """
        ),
        {
            "rid": sr_id,
            "cid": cid,
            "lid": body.loan_id,
            "rt": body.request_type,
            "cv": json.dumps({"emi_amount": float(loan.emi_amount), "outstanding_balance": float(loan.outstanding_balance)}),
            "pv": json.dumps({"proposed_emi": body.proposed_emi}),
            "ei": json.dumps(calc),
        },
    )
    db.commit()

    approval = create_approval_request(
        db=db,
        customer_id=cid,
        request_type="EMI_MODIFICATION",
        requested_change=f"Increase EMI on {body.loan_id} from ₹{float(loan.emi_amount):,.2f} to ₹{body.proposed_emi:,.2f}",
        proposed_values={"proposed_emi": body.proposed_emi, "revised_tenure_months": calc["revised_tenure_months"]},
        evidence_reference={"loan_id": body.loan_id, "interest_rate_unchanged": float(loan.interest_rate)},
        calculation_reference=calc,
        agent_recommendation=f"Saves ~₹{calc['estimated_interest_savings']:,.2f} interest ({calc['months_saved']} months earlier payoff).",
        loan_id=body.loan_id,
        servicing_request_id=sr_id,
        idempotency_key=f"IDEM-{sr_id}",
    )
    return {"servicing_request_id": sr_id, "calculation": calc, "approval_request": approval}


@router.get("/servicing-requests")
def list_servicing_requests(user: dict = Depends(require_customer), db: Session = Depends(get_db)):
    rows = db.execute(
        text("SELECT request_id, loan_id, request_type, request_status, created_at FROM servicing_requests WHERE customer_id = :cid ORDER BY created_at DESC"),
        {"cid": user["customer_id"]},
    ).fetchall()
    return {"servicing_requests": [{**dict(r._mapping), "created_at": r.created_at.isoformat()} for r in rows]}
