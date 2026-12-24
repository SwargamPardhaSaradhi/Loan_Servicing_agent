"""Bank Manager approval inbox & decision API routes (RBAC strictly enforced)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.authentication.auth_service import require_manager
from backend.database.connection import get_db
from backend.orchestration.graph import build_loan_servicing_graph
from backend.services.approval_service import decide_approval
from backend.services.report_pdf_service import build_customer_dossier, render_dossier_pdf
from backend.services.underwriting_service import run_strict_underwriting
import time
import uuid

router = APIRouter(prefix="/api/manager", tags=["manager"])


class DecisionRequest(BaseModel):
    comments: str | None = Field(default=None, max_length=500)


class ManagerAskRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)


@router.get("/loan-products")
def list_loan_products(
    manager: dict = Depends(require_manager),
    db: Session = Depends(get_db),
):
    """List all configured loan products, eligibility rules, document types & policies."""
    rules = db.execute(
        text(
            "SELECT rule_id, loan_type, minimum_income, minimum_credit_score, minimum_employment_months, "
            "max_dti_ratio_pct, minimum_age, maximum_age, minimum_tenure, maximum_tenure, "
            "effective_from, rule_description, is_active "
            "FROM loan_eligibility_rules ORDER BY is_active DESC, loan_type"
        )
    ).fetchall()
    doc_types = db.execute(
        text("SELECT document_type_id, document_name, document_category FROM document_types WHERE is_active = TRUE ORDER BY document_name")
    ).fetchall()
    reqs = db.execute(
        text("SELECT loan_type, document_type_id, is_mandatory FROM loan_document_requirements")
    ).fetchall()
    req_map: dict[str, list[str]] = {}
    for rq in reqs:
        if rq.is_mandatory:
            req_map.setdefault(rq.loan_type, []).append(rq.document_type_id)

    policies = db.execute(
        text("SELECT policy_id, policy_name, loan_type, policy_version, file_path FROM policy_documents WHERE is_active = TRUE")
    ).fetchall()
    pol_map: dict[str, dict] = {}
    for p in policies:
        pol_map[p.loan_type] = {
            "policy_id": p.policy_id,
            "policy_name": p.policy_name,
            "policy_version": p.policy_version,
        }

    return {
        "products": [
            {
                "rule_id": r.rule_id,
                "loan_type": r.loan_type,
                "minimum_income": float(r.minimum_income),
                "minimum_credit_score": int(r.minimum_credit_score),
                "minimum_employment_months": int(r.minimum_employment_months or 0),
                "max_dti_ratio_pct": float(r.max_dti_ratio_pct),
                "minimum_age": int(r.minimum_age),
                "maximum_age": int(r.maximum_age),
                "minimum_tenure": int(r.minimum_tenure),
                "maximum_tenure": int(r.maximum_tenure),
                "rule_description": r.rule_description or "",
                "is_active": bool(r.is_active),
                "mandatory_documents": req_map.get(r.loan_type, []),
                "policy": pol_map.get(r.loan_type),
            }
            for r in rules
        ],
        "document_types": [dict(d._mapping) for d in doc_types],
    }


@router.post("/loan-products")
async def create_loan_product(
    loan_type: str = Form(...),
    minimum_income: float = Form(25000),
    minimum_credit_score: int = Form(650),
    minimum_employment_months: int = Form(6),
    max_dti_ratio_pct: float = Form(50),
    minimum_age: int = Form(21),
    maximum_age: int = Form(65),
    minimum_tenure: int = Form(12),
    maximum_tenure: int = Form(84),
    interest_rate_pct: float = Form(10.5),
    rule_description: str = Form(""),
    required_doc_ids: str = Form("DT_PAN,DT_AADHAAR,DT_SALARY_SLIP,DT_BANK_STMT"),
    policy_pdf: UploadFile | None = File(default=None),
    manager: dict = Depends(require_manager),
    db: Session = Depends(get_db),
):
    """Add a new loan product, eligibility rule, mandatory docs & optional policy PDF (immediately active in chat & RAG)."""
    import re
    clean_lt = re.sub(r"[^A-Z0-9]+", "_", loan_type.strip().upper()).strip("_")
    if not clean_lt or len(clean_lt) < 2:
        raise HTTPException(status_code=400, detail="Loan type must be at least 2 alphanumeric characters.")

    existing = db.execute(
        text("SELECT rule_id FROM loan_eligibility_rules WHERE loan_type = :lt LIMIT 1"),
        {"lt": clean_lt},
    ).fetchone()
    if existing:
        raise HTTPException(status_code=409, detail=f"Loan product '{clean_lt}' already exists.")

    rule_id = f"RULE-{clean_lt}-01"
    desc = f"[RATE:{interest_rate_pct:.2f}%] {rule_description.strip() or f'Configurable {clean_lt.title()} Loan policy added by Bank Manager.'}"

    db.execute(
        text(
            """
            INSERT INTO loan_eligibility_rules (
                rule_id, loan_type, minimum_income, minimum_credit_score, minimum_employment_months,
                max_dti_ratio_pct, minimum_age, maximum_age, minimum_tenure, maximum_tenure,
                effective_from, rule_description, is_active
            ) VALUES (
                :rid, :lt, :inc, :cs, :emp, :dti, :mina, :maxa, :mint, :maxt, :ef, :descr, TRUE
            )
            """
        ),
        {
            "rid": rule_id,
            "lt": clean_lt,
            "inc": minimum_income,
            "cs": minimum_credit_score,
            "emp": minimum_employment_months,
            "dti": max_dti_ratio_pct,
            "mina": minimum_age,
            "maxa": maximum_age,
            "mint": minimum_tenure,
            "maxt": maximum_tenure,
            "ef": date.today(),
            "descr": desc[:500],
        },
    )

    doc_ids = [d.strip() for d in required_doc_ids.split(",") if d.strip()]
    for idx, did in enumerate(doc_ids, start=1):
        dt_exists = db.execute(
            text("SELECT document_type_id FROM document_types WHERE document_type_id = :id"),
            {"id": did},
        ).fetchone()
        if dt_exists:
            db.execute(
                text(
                    """
                    INSERT INTO loan_document_requirements (
                        requirement_id, loan_type, document_type_id, is_mandatory,
                        validity_days, required_verification_status, effective_from, requirement_description
                    ) VALUES (:reqid, :lt, :did, TRUE, 90, 'VERIFIED', :ef, :descr)
                    """
                ),
                {
                    "reqid": f"REQ-{clean_lt}-{idx:02d}",
                    "lt": clean_lt,
                    "did": did,
                    "ef": date.today(),
                    "descr": f"Mandatory for {clean_lt.title()} Loan (configured by Bank Manager).",
                },
            )

    policy_ingested = False
    if policy_pdf and policy_pdf.filename:
        raw = await policy_pdf.read()
        if raw:
            pol_dir = Path(__file__).resolve().parents[2] / "storage" / "policies"
            pol_dir.mkdir(parents=True, exist_ok=True)
            safe_name = f"{clean_lt.lower()}_loan_policy.pdf"
            pol_path = pol_dir / safe_name
            pol_path.write_bytes(raw)
            db.execute(
                text(
                    """
                    INSERT INTO policy_documents (policy_id, policy_name, loan_type, policy_version, file_path, effective_from, is_active)
                    VALUES (:pid, :pn, :lt, '1.0', :fp, :ef, TRUE)
                    """
                ),
                {
                    "pid": f"POL-{clean_lt}-01",
                    "pn": f"{clean_lt.replace('_', ' ').title()} Loan Policy",
                    "lt": clean_lt,
                    "fp": str(pol_path),
                    "ef": date.today(),
                },
            )
            policy_ingested = True

    db.execute(
        text(
            "INSERT INTO audit_logs (audit_id, action_type, table_name, record_id, performed_by, description) "
            "VALUES (:aid, 'LOAN_PRODUCT_CREATED', 'loan_eligibility_rules', :rec, :by, :descr)"
        ),
        {
            "aid": f"AUD-{uuid.uuid4().hex[:8].upper()}",
            "rec": rule_id,
            "by": manager["username"],
            "descr": f"Created new loan product {clean_lt} (min income ₹{minimum_income:,.0f}, min score {minimum_credit_score}, rate {interest_rate_pct}%).",
        },
    )
    db.commit()

    # Immediately re-ingest ChromaDB so Agent 3 finds the new policy PDF right away!
    if policy_ingested:
        try:
            from backend.rag.ingestion import ingest_policies
            ingest_policies(force=True)
        except Exception:
            pass

    return {
        "rule_id": rule_id,
        "loan_type": clean_lt,
        "interest_rate_pct": interest_rate_pct,
        "mandatory_documents": doc_ids,
        "policy_uploaded": policy_ingested,
        "message": f"New loan product '{clean_lt.replace('_', ' ').title()} Loan' is now active across the platform and AI chatbot!",
    }


@router.patch("/loan-products/{rule_id}/toggle")
def toggle_loan_product(
    rule_id: str,
    manager: dict = Depends(require_manager),
    db: Session = Depends(get_db),
):
    """Enable or disable a loan product rule (immediately reflected in chatbot availability)."""
    row = db.execute(
        text("SELECT rule_id, loan_type, is_active FROM loan_eligibility_rules WHERE rule_id = :rid"),
        {"rid": rule_id},
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Loan product rule not found.")
    new_val = not bool(row.is_active)
    db.execute(
        text("UPDATE loan_eligibility_rules SET is_active = :v WHERE rule_id = :rid"),
        {"v": new_val, "rid": rule_id},
    )
    db.commit()
    return {"rule_id": rule_id, "loan_type": row.loan_type, "is_active": new_val}


@router.get("/dashboard/stats")
def manager_dashboard_stats(
    manager: dict = Depends(require_manager),
    db: Session = Depends(get_db),
):
    """Aggregate portfolio KPIs for the Bank Manager Dashboard (live MySQL)."""
    total_customers = db.execute(text("SELECT COUNT(*) FROM customers")).scalar_one()
    active_loans = db.execute(text("SELECT COUNT(*) FROM loans WHERE loan_status = 'ACTIVE'")).scalar_one()
    total_outstanding = float(
        db.execute(text("SELECT COALESCE(SUM(outstanding_balance), 0) FROM loans WHERE loan_status = 'ACTIVE'")).scalar_one()
    )
    pending_apps = db.execute(
        text("SELECT COUNT(*) FROM loan_applications WHERE application_status IN ('PENDING_DOCUMENTS', 'UNDER_REVIEW')")
    ).scalar_one()
    approved_apps = db.execute(
        text("SELECT COUNT(*) FROM loan_applications WHERE application_status = 'APPROVED'")
    ).scalar_one()
    rejected_apps = db.execute(
        text("SELECT COUNT(*) FROM loan_applications WHERE application_status = 'REJECTED'")
    ).scalar_one()
    total_collected = float(
        db.execute(text("SELECT COALESCE(SUM(payment_amount), 0) FROM loan_payments WHERE payment_status = 'SUCCESS'")).scalar_one()
    )
    failed_payments = db.execute(
        text("SELECT COUNT(*) FROM loan_payments WHERE payment_status = 'FAILED'")
    ).scalar_one()
    overdue_count = db.execute(
        text("SELECT COUNT(*) FROM repayment_schedule WHERE payment_status = 'OVERDUE'")
    ).scalar_one()
    overdue_amount = float(
        db.execute(text("SELECT COALESCE(SUM(total_due - amount_paid), 0) FROM repayment_schedule WHERE payment_status = 'OVERDUE'")).scalar_one()
    )
    pending_approvals = db.execute(
        text("SELECT COUNT(*) FROM approval_requests WHERE approval_status = 'PENDING_MANAGER_APPROVAL'")
    ).scalar_one()

    recent_payments = [
        {
            "customer_id": r.customer_id,
            "customer_name": r.full_name,
            "loan_id": r.loan_id,
            "payment_date": r.payment_date.isoformat() if r.payment_date else None,
            "payment_amount": float(r.payment_amount),
            "payment_method": r.payment_method,
            "payment_status": r.payment_status,
            "failure_reason": r.failure_reason,
        }
        for r in db.execute(
            text(
                "SELECT l.customer_id, c.full_name, lp.loan_id, lp.payment_date, lp.payment_amount, "
                "lp.payment_method, lp.payment_status, lp.failure_reason "
                "FROM loan_payments lp JOIN loans l ON lp.loan_id = l.loan_id "
                "JOIN customers c ON l.customer_id = c.customer_id "
                "ORDER BY lp.payment_date DESC LIMIT 12"
            )
        ).fetchall()
    ]

    return {
        "total_customers": int(total_customers),
        "active_loans": int(active_loans),
        "total_outstanding": total_outstanding,
        "pending_applications": int(pending_apps),
        "approved_applications": int(approved_apps),
        "rejected_applications": int(rejected_apps),
        "total_collected": total_collected,
        "failed_payments": int(failed_payments),
        "overdue_count": int(overdue_count),
        "overdue_amount": overdue_amount,
        "pending_approvals": int(pending_approvals),
        "recent_payments": recent_payments,
    }


@router.get("/analytics")
def manager_analytics(
    manager: dict = Depends(require_manager),
    db: Session = Depends(get_db),
):
    """Comprehensive live MySQL analytics for Manager Portal pages 1, 3, 4 & 6."""
    loans_rows = db.execute(
        text(
            "SELECT l.loan_id, l.customer_id, c.full_name, l.loan_type, l.principal_amount, "
            "l.interest_rate, l.tenure_months, l.emi_amount, l.outstanding_balance, "
            "l.loan_start_date, l.maturity_date, l.loan_status "
            "FROM loans l JOIN customers c ON l.customer_id = c.customer_id "
            "ORDER BY l.loan_start_date DESC"
        )
    ).fetchall()
    loans = [
        {
            "loan_id": r.loan_id,
            "customer_id": r.customer_id,
            "customer_name": r.full_name,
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

    total_sanctioned = sum(l["principal_amount"] for l in loans)
    total_outstanding = sum(l["outstanding_balance"] for l in loans if l["loan_status"] == "ACTIVE")

    # Portfolio distribution by loan_type
    by_type: dict[str, float] = {}
    for l in loans:
        by_type[l["loan_type"]] = by_type.get(l["loan_type"], 0.0) + l["principal_amount"]
    portfolio_distribution = [{"name": k, "value": round(v, 2)} for k, v in by_type.items()]

    # Monthly disbursements
    disb_map: dict[str, float] = {}
    for l in loans:
        ym = (l["loan_start_date"] or "")[:7]
        if ym:
            disb_map[ym] = disb_map.get(ym, 0.0) + l["principal_amount"]
    monthly_disbursements = [{"month": k, "amount": round(v, 2)} for k, v in sorted(disb_map.items())]

    # All payments
    pay_rows = db.execute(
        text(
            "SELECT lp.payment_id, lp.loan_id, l.customer_id, c.full_name, lp.payment_date, "
            "lp.payment_amount, lp.payment_method, lp.payment_status, lp.payment_reference, lp.failure_reason "
            "FROM loan_payments lp JOIN loans l ON lp.loan_id = l.loan_id "
            "JOIN customers c ON l.customer_id = c.customer_id "
            "ORDER BY lp.payment_date DESC LIMIT 100"
        )
    ).fetchall()
    payments = [
        {
            "payment_id": r.payment_id,
            "loan_id": r.loan_id,
            "customer_id": r.customer_id,
            "customer_name": r.full_name,
            "payment_date": r.payment_date.isoformat() if r.payment_date else None,
            "payment_amount": float(r.payment_amount),
            "payment_method": r.payment_method,
            "payment_status": r.payment_status,
            "payment_reference": r.payment_reference,
            "failure_reason": r.failure_reason,
        }
        for r in pay_rows
    ]

    # Monthly collections & payment status distribution
    coll_map: dict[str, dict[str, float]] = {}
    status_map: dict[str, int] = {}
    for p in payments:
        status_map[p["payment_status"]] = status_map.get(p["payment_status"], 0) + 1
        ym = (p["payment_date"] or "")[:7]
        if ym:
            entry = coll_map.setdefault(ym, {"month": ym, "collected": 0.0, "failed": 0.0})
            if p["payment_status"] == "SUCCESS":
                entry["collected"] += p["payment_amount"]
            elif p["payment_status"] == "FAILED":
                entry["failed"] += p["payment_amount"]
    monthly_collections = [
        {"month": k, "collected": round(v["collected"], 2), "failed": round(v["failed"], 2)}
        for k, v in sorted(coll_map.items())
    ]
    payment_status_distribution = [{"name": k, "value": v} for k, v in status_map.items()]

    # Recent applications (all)
    app_rows = db.execute(
        text(
            "SELECT la.application_id, la.customer_id, c.full_name, la.loan_type, la.requested_amount, "
            "la.requested_tenure_months, la.application_date, la.application_status, la.rejection_reason "
            "FROM loan_applications la JOIN customers c ON la.customer_id = c.customer_id "
            "ORDER BY la.application_date DESC LIMIT 50"
        )
    ).fetchall()
    applications = [
        {
            "application_id": r.application_id,
            "customer_id": r.customer_id,
            "customer_name": r.full_name,
            "loan_type": r.loan_type,
            "requested_amount": float(r.requested_amount),
            "requested_tenure_months": int(r.requested_tenure_months),
            "application_date": r.application_date.isoformat() if r.application_date else None,
            "application_status": r.application_status,
            "rejection_reason": r.rejection_reason,
        }
        for r in app_rows
    ]

    # Audit logs for monitoring
    audit_rows = db.execute(
        text(
            "SELECT audit_id, customer_id, action_type, table_name, performed_by, action_timestamp, description "
            "FROM audit_logs ORDER BY action_timestamp DESC LIMIT 25"
        )
    ).fetchall()
    audit_logs = [
        {
            "audit_id": r.audit_id,
            "customer_id": r.customer_id,
            "action_type": r.action_type,
            "table_name": r.table_name,
            "performed_by": r.performed_by,
            "action_timestamp": r.action_timestamp.isoformat() if r.action_timestamp else None,
            "description": r.description,
        }
        for r in audit_rows
    ]

    # Principal vs interest totals across repayment_schedule
    pi = db.execute(
        text(
            "SELECT COALESCE(SUM(principal_due),0) AS p, COALESCE(SUM(interest_due),0) AS i, "
            "COALESCE(SUM(amount_paid),0) AS paid FROM repayment_schedule"
        )
    ).fetchone()

    return {
        "total_sanctioned": round(total_sanctioned, 2),
        "total_disbursed": round(total_sanctioned, 2),
        "total_outstanding": round(total_outstanding, 2),
        "total_collected": round(float(pi.paid or 0), 2),
        "total_principal_due": round(float(pi.p or 0), 2),
        "total_interest_due": round(float(pi.i or 0), 2),
        "portfolio_distribution": portfolio_distribution,
        "monthly_disbursements": monthly_disbursements,
        "monthly_collections": monthly_collections,
        "payment_status_distribution": payment_status_distribution,
        "loans": loans,
        "payments": payments,
        "applications": applications,
        "audit_logs": audit_logs,
    }


@router.get("/customers")
def search_customers(
    q: str = "",
    manager: dict = Depends(require_manager),
    db: Session = Depends(get_db),
):
    """Search all customers by ID, name, city, or employer (manager-only RBAC)."""
    like = f"%{q.strip()}%"
    rows = db.execute(
        text(
            """
            SELECT c.customer_id, c.full_name, c.city, c.state, c.customer_status,
                   e.employer_name, e.monthly_income,
                   (SELECT ca.credit_score FROM credit_assessments ca
                    WHERE ca.customer_id = c.customer_id ORDER BY ca.assessment_date DESC LIMIT 1) AS credit_score,
                   (SELECT COUNT(*) FROM loans l
                    WHERE l.customer_id = c.customer_id AND l.loan_status = 'ACTIVE') AS active_loans,
                   (SELECT COUNT(*) FROM repayment_schedule rs
                    JOIN loans l ON rs.loan_id = l.loan_id
                    WHERE l.customer_id = c.customer_id AND rs.payment_status = 'OVERDUE') AS overdue_count
            FROM customers c
            LEFT JOIN customer_employment e ON c.customer_id = e.customer_id AND e.employment_status = 'ACTIVE'
            WHERE (:q = '' OR c.customer_id LIKE :like OR c.full_name LIKE :like
                   OR c.city LIKE :like OR e.employer_name LIKE :like)
            ORDER BY c.customer_id
            """
        ),
        {"q": q.strip(), "like": like},
    ).fetchall()
    return {
        "customers": [
            {
                "customer_id": r.customer_id,
                "full_name": r.full_name,
                "city": r.city,
                "state": r.state,
                "customer_status": r.customer_status,
                "employer_name": r.employer_name,
                "monthly_income": float(r.monthly_income) if r.monthly_income is not None else None,
                "credit_score": int(r.credit_score) if r.credit_score is not None else None,
                "active_loans": int(r.active_loans or 0),
                "overdue_count": int(r.overdue_count or 0),
            }
            for r in rows
        ]
    }


@router.get("/customers/{customer_id}/report")
def get_customer_report(
    customer_id: str,
    manager: dict = Depends(require_manager),
    db: Session = Depends(get_db),
):
    """Generate complete live underwriting & recent-activity report for a selected customer."""
    cust = db.execute(
        text("SELECT customer_id, full_name, date_of_birth, city, state, email, customer_status FROM customers WHERE customer_id = :cid"),
        {"cid": customer_id},
    ).fetchone()
    if not cust:
        raise HTTPException(status_code=404, detail="Customer not found.")

    reports = [
        run_strict_underwriting(db, customer_id, "PERSONAL", 500000.0, 36),
        run_strict_underwriting(db, customer_id, "VEHICLE", 500000.0, 48),
        run_strict_underwriting(db, customer_id, "HOME", 2000000.0, 240),
    ]
    recent_payments = [
        {
            "payment_date": r.payment_date.isoformat(),
            "payment_amount": float(r.payment_amount),
            "payment_method": r.payment_method,
            "payment_status": r.payment_status,
            "failure_reason": r.failure_reason,
        }
        for r in db.execute(
            text(
                "SELECT lp.payment_date, lp.payment_amount, lp.payment_method, lp.payment_status, lp.failure_reason "
                "FROM loan_payments lp JOIN loans l ON lp.loan_id = l.loan_id "
                "WHERE l.customer_id = :cid ORDER BY lp.payment_date DESC LIMIT 10"
            ),
            {"cid": customer_id},
        ).fetchall()
    ]
    recent_audit = [
        {
            "action_type": r.action_type,
            "performed_by": r.performed_by,
            "action_timestamp": r.action_timestamp.isoformat() if r.action_timestamp else None,
            "description": r.description,
        }
        for r in db.execute(
            text(
                "SELECT action_type, performed_by, action_timestamp, description "
                "FROM audit_logs WHERE customer_id = :cid ORDER BY action_timestamp DESC LIMIT 10"
            ),
            {"cid": customer_id},
        ).fetchall()
    ]
    dossier = build_customer_dossier(db, customer_id, "PERSONAL", 500000.0, 36)
    return {
        "customer": dossier["customer"],
        "summary": dossier["underwriting"],
        "narrative_rationale": dossier["narrative_rationale"],
        "underwriting_reports": reports,
        "income_history": dossier["income_history"],
        "recent_payments": recent_payments,
        "transaction_ledger": dossier["transaction_ledger"],
        "customer_documents": dossier["customer_documents"],
        "uploaded_documents": dossier["uploaded_documents"],
        "policy_clauses": dossier["policy_clauses"],
        "recent_activity": recent_audit,
    }


@router.get("/customers/{customer_id}/report/pdf")
def download_customer_report_pdf(
    customer_id: str,
    loan_type: str = "PERSONAL",
    amount: float = 500000.0,
    tenure: int = 36,
    inline: bool = False,
    manager: dict = Depends(require_manager),
    db: Session = Depends(get_db),
):
    """Generate and view/download a comprehensive styled A4 PDF underwriting & customer intelligence report."""
    try:
        dossier = build_customer_dossier(db, customer_id, loan_type.upper(), amount, tenure)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    pdf_bytes = render_dossier_pdf(dossier)
    filename = f"{customer_id}_{loan_type.upper()}_Underwriting_Report.pdf"
    disp = "inline" if inline else "attachment"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'{disp}; filename="{filename}"'},
    )


@router.get("/approvals/{approval_id}/report/pdf")
def download_approval_report_pdf(
    approval_id: str,
    inline: bool = False,
    manager: dict = Depends(require_manager),
    db: Session = Depends(get_db),
):
    """View/download the saved underwriting dossier PDF attached to a specific approval request."""
    from pathlib import Path

    r = db.execute(
        text("SELECT * FROM approval_requests WHERE approval_request_id = :aid"),
        {"aid": approval_id},
    ).fetchone()
    if not r:
        raise HTTPException(status_code=404, detail="Approval request not found.")
    ev = _parse_json(r.evidence_reference) or {}
    saved_path = ev.get("pdf_path")
    filename = ev.get("pdf_filename") or f"{approval_id}_{r.customer_id}_Dossier.pdf"
    disp = "inline" if inline else "attachment"

    if saved_path and Path(saved_path).is_file():
        return Response(
            content=Path(saved_path).read_bytes(),
            media_type="application/pdf",
            headers={"Content-Disposition": f'{disp}; filename="{filename}"'},
        )

    pv = _parse_json(r.proposed_values) or {}
    lt = pv.get("loan_type") or "PERSONAL"
    amt = float(pv.get("requested_amount") or 500000.0)
    ten = int(pv.get("requested_tenure_months") or 36)
    dossier = build_customer_dossier(
        db, r.customer_id, lt, amt, ten,
        application_id=r.application_id,
        approval_request_id=r.approval_request_id,
    )
    pdf_bytes = render_dossier_pdf(dossier)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'{disp}; filename="{filename}"'},
    )


@router.post("/customers/{customer_id}/ask")
def manager_ask_about_customer(
    customer_id: str,
    body: ManagerAskRequest,
    manager: dict = Depends(require_manager),
    db: Session = Depends(get_db),
):
    """Run the 4-agent LangGraph pipeline in STRICT READ-ONLY Bank Manager Intelligence mode."""
    cust = db.execute(
        text("SELECT customer_id, full_name FROM customers WHERE customer_id = :cid"),
        {"cid": customer_id},
    ).fetchone()
    if not cust:
        raise HTTPException(status_code=404, detail="Customer not found.")

    req_id = f"MGR-{uuid.uuid4().hex[:8].upper()}"
    graph = build_loan_servicing_graph(db)
    final_state = graph.invoke(
        {
            "request_id": req_id,
            "conversation_id": f"MGR-CONV-{customer_id}",
            "user_id": manager["id"],
            "username": manager["username"],
            "viewer_role": "BANK_MANAGER",
            "customer_id": cust.customer_id,
            "customer_name": cust.full_name,
            "user_message": body.message,
            "execution_events": [],
            "started_at": time.perf_counter(),
        }
    )
    return {
        "request_id": req_id,
        "customer_id": cust.customer_id,
        "customer_name": cust.full_name,
        "message": final_state.get("final_response", ""),
        "ui_action": "TEXT",
        "data": {},
        "execution_events": final_state.get("execution_events", []),
    }


def _parse_json(val):
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return val
    return val


@router.get("/pending-approvals")
def list_pending_approvals(
    manager: dict = Depends(require_manager),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        text(
            """
            SELECT ar.*, c.full_name AS customer_name
            FROM approval_requests ar
            JOIN customers c ON ar.customer_id = c.customer_id
            ORDER BY FIELD(ar.approval_status, 'PENDING_MANAGER_APPROVAL', 'INFO_REQUESTED', 'APPROVED', 'REJECTED'),
                     ar.created_at DESC
            """
        )
    ).fetchall()
    items = []
    for r in rows:
        items.append(
            {
                "approval_request_id": r.approval_request_id,
                "customer_id": r.customer_id,
                "customer_name": r.customer_name,
                "application_id": r.application_id,
                "loan_id": r.loan_id,
                "request_type": r.request_type,
                "requested_change": r.requested_change,
                "proposed_values": _parse_json(r.proposed_values),
                "evidence_reference": _parse_json(r.evidence_reference),
                "calculation_reference": _parse_json(r.calculation_reference),
                "agent_recommendation": r.agent_recommendation,
                "approval_status": r.approval_status,
                "manager_comments": r.manager_comments,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
            }
        )
    return {"approvals": items}


@router.get("/approvals/{approval_id}")
def get_approval_detail(
    approval_id: str,
    manager: dict = Depends(require_manager),
    db: Session = Depends(get_db),
):
    r = db.execute(
        text(
            "SELECT ar.*, c.full_name AS customer_name FROM approval_requests ar "
            "JOIN customers c ON ar.customer_id = c.customer_id WHERE ar.approval_request_id = :aid"
        ),
        {"aid": approval_id},
    ).fetchone()
    if not r:
        raise HTTPException(status_code=404, detail="Approval request not found.")
    history = db.execute(
        text("SELECT action, comments, created_at FROM approval_history WHERE approval_request_id = :aid ORDER BY created_at DESC"),
        {"aid": approval_id},
    ).fetchall()
    return {
        "approval": {
            "approval_request_id": r.approval_request_id,
            "customer_id": r.customer_id,
            "customer_name": r.customer_name,
            "application_id": r.application_id,
            "loan_id": r.loan_id,
            "request_type": r.request_type,
            "requested_change": r.requested_change,
            "proposed_values": _parse_json(r.proposed_values),
            "evidence_reference": _parse_json(r.evidence_reference),
            "calculation_reference": _parse_json(r.calculation_reference),
            "agent_recommendation": r.agent_recommendation,
            "approval_status": r.approval_status,
            "manager_comments": r.manager_comments,
        },
        "history": [{**dict(h._mapping), "created_at": h.created_at.isoformat()} for h in history],
    }


@router.post("/approvals/{approval_id}/approve")
def approve_request(
    approval_id: str,
    body: DecisionRequest,
    manager: dict = Depends(require_manager),
    db: Session = Depends(get_db),
):
    return decide_approval(db, manager, approval_id, "APPROVED", body.comments or "Approved by Bank Manager")


@router.post("/approvals/{approval_id}/reject")
def reject_request(
    approval_id: str,
    body: DecisionRequest,
    manager: dict = Depends(require_manager),
    db: Session = Depends(get_db),
):
    return decide_approval(db, manager, approval_id, "REJECTED", body.comments)


@router.post("/approvals/{approval_id}/request-information")
def request_more_info(
    approval_id: str,
    body: DecisionRequest,
    manager: dict = Depends(require_manager),
    db: Session = Depends(get_db),
):
    return decide_approval(db, manager, approval_id, "INFO_REQUESTED", body.comments)
