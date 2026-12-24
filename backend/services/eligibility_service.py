"""Deterministic eligibility & document completeness evaluation using real MySQL data."""

from __future__ import annotations

from datetime import date
from typing import Any
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.config import REFERENCE_DATE
from backend.services.emi_calculator import calculate_emi


def _compute_age(dob: date, ref_str: str = REFERENCE_DATE) -> int:
    ref = date.fromisoformat(ref_str)
    return ref.year - dob.year - ((ref.month, ref.day) < (dob.month, dob.day))


def evaluate_new_loan_eligibility(
    db: Session,
    customer_id: str,
    loan_type: str,
    requested_amount: float,
    requested_tenure_months: int,
) -> dict[str, Any]:
    """
    Separates:
    - financial_eligibility (ELIGIBLE / INELIGIBLE)
    - document_completeness (COMPLETE / PENDING_DOCUMENTS)
    - identity_verification (TEST_ONLY_UNVERIFIED / PENDING)
    - approval_status (PENDING_MANAGER_APPROVAL — never auto-approved)
    """
    lt = loan_type.upper()
    cust = db.execute(
        text("SELECT customer_id, full_name, date_of_birth FROM customers WHERE customer_id = :cid"),
        {"cid": customer_id},
    ).fetchone()
    emp = db.execute(
        text(
            "SELECT employer_name, monthly_income FROM customer_employment "
            "WHERE customer_id = :cid AND employment_status = 'ACTIVE'"
        ),
        {"cid": customer_id},
    ).fetchone()
    sal_months = db.execute(
        text(
            "SELECT COUNT(*) FROM customer_income_transactions "
            "WHERE customer_id = :cid AND transaction_type = 'SALARY_CREDIT' AND transaction_status = 'CREDITED'"
        ),
        {"cid": customer_id},
    ).scalar_one()
    ca = db.execute(
        text(
            "SELECT credit_score, report_reference FROM credit_assessments "
            "WHERE customer_id = :cid ORDER BY assessment_date DESC LIMIT 1"
        ),
        {"cid": customer_id},
    ).fetchone()
    existing_loans = db.execute(
        text("SELECT loan_id, emi_amount, loan_status FROM loans WHERE customer_id = :cid AND loan_status = 'ACTIVE'"),
        {"cid": customer_id},
    ).fetchall()
    overdue_cnt = db.execute(
        text(
            "SELECT COUNT(*) FROM repayment_schedule rs JOIN loans l ON rs.loan_id = l.loan_id "
            "WHERE l.customer_id = :cid AND rs.payment_status = 'OVERDUE'"
        ),
        {"cid": customer_id},
    ).scalar_one()
    rule = db.execute(
        text(
            "SELECT minimum_income, minimum_credit_score, minimum_employment_months, max_dti_ratio_pct, "
            "minimum_age, maximum_age, minimum_tenure, maximum_tenure "
            "FROM loan_eligibility_rules WHERE loan_type = :lt AND is_active = TRUE LIMIT 1"
        ),
        {"lt": lt},
    ).fetchone()

    rate_map = {"PERSONAL": 11.0, "VEHICLE": 13.0, "HOME": 9.25}
    rate = rate_map.get(lt, 11.0)
    proposed_emi = float(calculate_emi(requested_amount, rate, requested_tenure_months))
    existing_emi = sum(float(l.emi_amount) for l in existing_loans)
    income = float(emp.monthly_income) if emp else 0.0
    score = int(ca.credit_score) if ca else 0
    age = _compute_age(cust.date_of_birth)
    dti_pct = round(((existing_emi + proposed_emi) / income) * 100.0, 2) if income > 0 else 100.0

    checks = [
        {"rule": "AGE", "required": f"{rule.minimum_age}-{rule.maximum_age} yrs", "actual": f"{age} yrs", "passed": rule.minimum_age <= age <= rule.maximum_age},
        {"rule": "MIN_INCOME", "required": f"₹{float(rule.minimum_income):,.2f}", "actual": f"₹{income:,.2f}", "passed": income >= float(rule.minimum_income)},
        {"rule": "EMPLOYMENT_DURATION", "required": f">= {rule.minimum_employment_months} months", "actual": f"{sal_months} months", "passed": sal_months >= int(rule.minimum_employment_months)},
        {"rule": "CREDIT_SCORE", "required": f">= {rule.minimum_credit_score}", "actual": f"{score}", "passed": score >= int(rule.minimum_credit_score)},
        {"rule": "MAX_DTI", "required": f"<= {float(rule.max_dti_ratio_pct):.2f}%", "actual": f"{dti_pct:.2f}%", "passed": dti_pct <= float(rule.max_dti_ratio_pct)},
        {"rule": "REPAYMENT_STANDING", "required": "0 overdue installments", "actual": f"{overdue_cnt} overdue", "passed": overdue_cnt == 0},
        {"rule": "TENURE", "required": f"{rule.minimum_tenure}-{rule.maximum_tenure} months", "actual": f"{requested_tenure_months} months", "passed": rule.minimum_tenure <= requested_tenure_months <= rule.maximum_tenure},
    ]
    failed_checks = [c for c in checks if not c["passed"]]
    financial_status = "ELIGIBLE" if not failed_checks else "INELIGIBLE"

    # Check document availability across BOTH existing customer_documents AND new uploaded_documents
    reqs = db.execute(
        text(
            """
            SELECT ldr.document_type_id, dt.document_name
            FROM loan_document_requirements ldr
            JOIN document_types dt ON ldr.document_type_id = dt.document_type_id
            WHERE ldr.loan_type = :lt AND ldr.is_mandatory = TRUE
            ORDER BY dt.document_name
            """
        ),
        {"lt": lt},
    ).fetchall()

    existing_docs = db.execute(
        text(
            "SELECT document_type_id, verification_status FROM customer_documents "
            "WHERE customer_id = :cid AND is_active = TRUE"
        ),
        {"cid": customer_id},
    ).fetchall()
    existing_map = {d.document_type_id: d.verification_status for d in existing_docs}

    uploaded_docs = db.execute(
        text(
            "SELECT document_type, verification_status FROM uploaded_documents "
            "WHERE customer_id = :cid AND upload_status = 'UPLOADED'"
        ),
        {"cid": customer_id},
    ).fetchall()
    # Map friendly names -> document_type_id
    type_alias = {
        "PAN": "DT_PAN", "PAN_CARD": "DT_PAN", "DT_PAN": "DT_PAN",
        "AADHAAR": "DT_AADHAAR", "AADHAAR_CARD": "DT_AADHAAR", "DT_AADHAAR": "DT_AADHAAR",
        "SALARY_SLIP": "DT_SALARY_SLIP", "DT_SALARY_SLIP": "DT_SALARY_SLIP",
        "BANK_STATEMENT": "DT_BANK_STMT", "DT_BANK_STMT": "DT_BANK_STMT",
        "EMPLOYMENT_PROOF": "DT_EMP_PROOF", "DT_EMP_PROOF": "DT_EMP_PROOF",
        "FORM_16": "DT_FORM_16", "DT_FORM_16": "DT_FORM_16",
        "VEHICLE_QUOTATION": "DT_VEH_QUOTE", "DT_VEH_QUOTE": "DT_VEH_QUOTE",
    }
    for u in uploaded_docs:
        mapped = type_alias.get(u.document_type.upper(), u.document_type.upper())
        existing_map.setdefault(mapped, u.verification_status)

    missing_docs = []
    available_docs = []
    identity_note = "REAL_KYC_REQUIRED_IN_PRODUCTION"
    for r in reqs:
        if r.document_type_id == "DT_FORM_16" and lt == "PERSONAL" and requested_amount < 500000:
            continue
        if r.document_type_id in existing_map:
            status = existing_map[r.document_type_id]
            available_docs.append({"document_type_id": r.document_type_id, "document_name": r.document_name, "status": status})
            if status == "TEST_ONLY_UNVERIFIED":
                identity_note = "identity verification unavailable - test document"
        else:
            missing_docs.append({"document_type_id": r.document_type_id, "document_name": r.document_name})

    doc_status = "COMPLETE" if not missing_docs else "PENDING_DOCUMENTS"

    return {
        "customer_id": customer_id,
        "loan_type": lt,
        "requested_amount": requested_amount,
        "requested_tenure_months": requested_tenure_months,
        "interest_rate_pct": rate,
        "estimated_emi": proposed_emi,
        "existing_monthly_emi": existing_emi,
        "dti_ratio_pct": dti_pct,
        "financial_eligibility": financial_status,
        "checks": checks,
        "failed_checks": failed_checks,
        "document_completeness": doc_status,
        "available_documents": available_docs,
        "missing_documents": missing_docs,
        "identity_verification": identity_note,
        "approval_status": "PENDING_MANAGER_APPROVAL" if (financial_status == "ELIGIBLE" and doc_status == "COMPLETE") else doc_status,
    }
