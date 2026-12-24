"""
Strict Deterministic 12-Stage Loan Underwriting & Eligibility Engine
--------------------------------------------------------------------
Evaluates every new loan request strictly from live MySQL records BEFORE
requesting documents or preparing a sanction proposal.
The LLM may NEVER override a decision produced by this module.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.config import REFERENCE_DATE
from backend.services.emi_calculator import calculate_emi

RATE_MAP = {"PERSONAL": 11.0, "VEHICLE": 13.0, "HOME": 9.25}


def _age_years(dob: date, ref_str: str = REFERENCE_DATE) -> int:
    ref = date.fromisoformat(ref_str)
    return ref.year - dob.year - ((ref.month, ref.day) < (dob.month, dob.day))


def _repayment_investigation(db: Session, customer_id: str) -> dict[str, Any]:
    """Reconcile repayment_schedule, loan_payments & loan_transactions without double-counting."""
    sched_rows = db.execute(
        text(
            "SELECT rs.loan_id, rs.installment_number, rs.due_date, rs.total_due, rs.amount_paid, rs.payment_status, rs.paid_date "
            "FROM repayment_schedule rs JOIN loans l ON rs.loan_id = l.loan_id "
            "WHERE l.customer_id = :cid AND rs.due_date <= :ref ORDER BY rs.due_date"
        ),
        {"cid": customer_id, "ref": REFERENCE_DATE},
    ).fetchall()

    pay_rows = db.execute(
        text(
            "SELECT lp.loan_id, lp.schedule_id, lp.payment_date, lp.payment_amount, lp.payment_status, lp.failure_reason "
            "FROM loan_payments lp JOIN loans l ON lp.loan_id = l.loan_id "
            "WHERE l.customer_id = :cid ORDER BY lp.payment_date"
        ),
        {"cid": customer_id},
    ).fetchall()

    fee_rows = db.execute(
        text(
            "SELECT lt.loan_id, lt.amount, lt.transaction_date "
            "FROM loan_transactions lt JOIN loans l ON lt.loan_id = l.loan_id "
            "WHERE l.customer_id = :cid AND lt.transaction_type = 'LATE_FEE'"
        ),
        {"cid": customer_id},
    ).fetchall()

    total_due = len(sched_rows)
    paid_count = sum(1 for r in sched_rows if r.payment_status == "PAID")
    late_paid_count = sum(
        1 for r in sched_rows if r.payment_status == "PAID" and r.paid_date and r.paid_date > r.due_date
    )
    on_time_count = paid_count - late_paid_count
    currently_overdue = sum(1 for r in sched_rows if r.payment_status == "OVERDUE")
    overdue_amount = round(
        sum(float(r.total_due) - float(r.amount_paid) for r in sched_rows if r.payment_status == "OVERDUE"), 2
    )
    partial_count = sum(1 for r in sched_rows if r.payment_status == "PARTIALLY_PAID")
    failed_attempts = sum(1 for p in pay_rows if p.payment_status == "FAILED")
    reversed_count = sum(1 for p in pay_rows if p.payment_status == "REVERSED")
    late_fees_total = round(sum(float(f.amount) for f in fee_rows), 2)

    if total_due == 0:
        regularity_pct = None
        trend = "NO_HISTORY"
    else:
        regularity_pct = round((on_time_count / total_due) * 100.0, 1)
        if currently_overdue > 0:
            trend = "DETERIORATING"
        elif late_paid_count > 0 or failed_attempts > 0:
            trend = "IRREGULAR"
        else:
            trend = "STABLE_ON_TIME"

    return {
        "total_installments_due": total_due,
        "paid_installments": paid_count,
        "paid_on_time": on_time_count,
        "late_payments": late_paid_count,
        "partial_payments": partial_count,
        "failed_payment_attempts": failed_attempts,
        "reversed_payments": reversed_count,
        "currently_overdue": currently_overdue,
        "overdue_amount": overdue_amount,
        "late_fees_total": late_fees_total,
        "on_time_regularity_pct": regularity_pct,
        "trend": trend,
    }


def _income_investigation(db: Session, customer_id: str) -> dict[str, Any]:
    rows = db.execute(
        text(
            "SELECT transaction_date, amount FROM customer_income_transactions "
            "WHERE customer_id = :cid AND transaction_type = 'SALARY_CREDIT' AND transaction_status = 'CREDITED' "
            "ORDER BY transaction_date"
        ),
        {"cid": customer_id},
    ).fetchall()
    if not rows:
        return {"months_recorded": 0, "min_monthly": None, "max_monthly": None, "avg_monthly": None, "consistent": False, "first_date": None, "latest_date": None}
    amounts = [float(r.amount) for r in rows]
    min_a, max_a = min(amounts), max(amounts)
    avg_a = round(sum(amounts) / len(amounts), 2)
    consistent = (max_a - min_a) <= (avg_a * 0.15) if avg_a > 0 else False
    return {
        "months_recorded": len(rows),
        "min_monthly": min_a,
        "max_monthly": max_a,
        "avg_monthly": avg_a,
        "consistent": consistent,
        "first_date": rows[0].transaction_date.isoformat(),
        "latest_date": rows[-1].transaction_date.isoformat(),
    }


def _credit_investigation(db: Session, customer_id: str) -> dict[str, Any]:
    rows = db.execute(
        text(
            "SELECT assessment_id, credit_score, assessment_date, report_reference "
            "FROM credit_assessments WHERE customer_id = :cid ORDER BY assessment_date DESC"
        ),
        {"cid": customer_id},
    ).fetchall()
    if not rows:
        return {"latest_score": None, "previous_score": None, "score_change": None, "trend": "UNAVAILABLE", "report_reference": None, "delinquent_accounts": 0}
    latest = rows[0]
    prev = rows[1] if len(rows) > 1 else None
    delta = int(latest.credit_score) - int(prev.credit_score) if prev else None
    delinq = db.execute(
        text(
            "SELECT COUNT(*) FROM credit_report_accounts "
            "WHERE assessment_id = :aid AND account_status IN ('DELINQUENT', 'WRITTEN_OFF')"
        ),
        {"aid": latest.assessment_id},
    ).scalar_one()
    trend = "STABLE" if delta is None else ("IMPROVING" if delta > 0 else ("DETERIORATING" if delta < 0 else "STABLE"))
    return {
        "latest_score": int(latest.credit_score),
        "previous_score": int(prev.credit_score) if prev else None,
        "score_change": delta,
        "trend": trend,
        "report_reference": latest.report_reference,
        "delinquent_accounts": int(delinq),
    }


def run_strict_underwriting(
    db: Session,
    customer_id: str,
    loan_type: str,
    requested_amount: float,
    requested_tenure_months: int,
) -> dict[str, Any]:
    """Execute the strict 12-stage deterministic underwriting assessment."""
    lt = loan_type.upper()

    cust = db.execute(
        text("SELECT customer_id, full_name, date_of_birth, customer_status FROM customers WHERE customer_id = :cid"),
        {"cid": customer_id},
    ).fetchone()
    emp = db.execute(
        text(
            "SELECT employer_name, employment_type, monthly_income, employment_start_date, employment_status "
            "FROM customer_employment WHERE customer_id = :cid AND employment_status = 'ACTIVE'"
        ),
        {"cid": customer_id},
    ).fetchone()
    loans = db.execute(
        text(
            "SELECT loan_id, loan_type, principal_amount, interest_rate, tenure_months, emi_amount, outstanding_balance, loan_status "
            "FROM loans WHERE customer_id = :cid AND loan_status = 'ACTIVE'"
        ),
        {"cid": customer_id},
    ).fetchall()
    rule = db.execute(
        text(
            "SELECT rule_id, minimum_income, minimum_credit_score, minimum_employment_months, max_dti_ratio_pct, "
            "minimum_age, maximum_age, minimum_tenure, maximum_tenure, rule_description "
            "FROM loan_eligibility_rules WHERE loan_type = :lt AND is_active = TRUE LIMIT 1"
        ),
        {"lt": lt},
    ).fetchone()
    policy = db.execute(
        text(
            "SELECT policy_id, policy_name, policy_version, file_path "
            "FROM policy_documents WHERE loan_type = :lt AND is_active = TRUE LIMIT 1"
        ),
        {"lt": lt},
    ).fetchone()

    repayment = _repayment_investigation(db, customer_id)
    income_hist = _income_investigation(db, customer_id)
    credit = _credit_investigation(db, customer_id)

    import re as _re
    m_rate = _re.search(r"\[RATE:([\d.]+)%\]", str(rule.rule_description or "")) if rule else None
    rate = float(m_rate.group(1)) if m_rate else RATE_MAP.get(lt, 11.0)
    proposed_emi = float(calculate_emi(requested_amount, rate, requested_tenure_months))
    existing_emi = round(sum(float(l.emi_amount) for l in loans), 2)
    existing_balance = round(sum(float(l.outstanding_balance) for l in loans), 2)
    total_emi = round(existing_emi + proposed_emi, 2)

    passed_conditions: list[dict[str, Any]] = []
    failed_conditions: list[dict[str, Any]] = []
    unverified_conditions: list[dict[str, Any]] = []
    risk_flags: list[str] = []

    def check(stage: str, code: str, required: str, actual: str, outcome: str, source: str) -> None:
        item = {"stage": stage, "rule": code, "required": required, "actual": actual, "outcome": outcome, "source": source}
        if outcome == "PASS":
            passed_conditions.append(item)
        elif outcome == "FAIL":
            failed_conditions.append(item)
        else:
            unverified_conditions.append(item)

    policy_ref = f"{policy.policy_id} v{policy.policy_version} ({policy.file_path})" if policy else "CONFIGURED_RULES"

    # Stage 1: Identity & customer status
    if not cust:
        check("1_CUSTOMER_STATUS", "CUSTOMER_ACTIVE", "Active customer profile", "NOT_FOUND", "UNVERIFIED", "customers")
    else:
        check(
            "1_CUSTOMER_STATUS", "CUSTOMER_ACTIVE", "ACTIVE", cust.customer_status,
            "PASS" if cust.customer_status == "ACTIVE" else "FAIL", f"customers.{customer_id}",
        )

    # Stage 2: Age & Tenure
    if cust and rule:
        age = _age_years(cust.date_of_birth)
        check(
            "2_BASIC_ELIGIBILITY", "AGE_RANGE", f"{rule.minimum_age}-{rule.maximum_age} yrs", f"{age} yrs",
            "PASS" if rule.minimum_age <= age <= rule.maximum_age else "FAIL", policy_ref,
        )
        check(
            "2_BASIC_ELIGIBILITY", "TENURE_RANGE", f"{rule.minimum_tenure}-{rule.maximum_tenure} months",
            f"{requested_tenure_months} months",
            "PASS" if rule.minimum_tenure <= requested_tenure_months <= rule.maximum_tenure else "FAIL", policy_ref,
        )

    # Stage 3: Income Eligibility
    monthly_income = float(emp.monthly_income) if emp else None
    if monthly_income is None:
        check("3_INCOME", "MIN_INCOME", f">= ₹{float(rule.minimum_income):,.2f}", "UNAVAILABLE", "UNVERIFIED", "customer_employment")
    else:
        check(
            "3_INCOME", "MIN_INCOME", f">= ₹{float(rule.minimum_income):,.2f}", f"₹{monthly_income:,.2f}",
            "PASS" if monthly_income >= float(rule.minimum_income) else "FAIL", f"customer_employment + {policy_ref}",
        )

    # Stage 4: Employment & Income Stability
    months_hist = income_hist["months_recorded"]
    if not emp or months_hist == 0:
        check("4_EMPLOYMENT", "EMPLOYMENT_DURATION", f">= {rule.minimum_employment_months} months", "UNAVAILABLE", "UNVERIFIED", "customer_income_transactions")
    else:
        check(
            "4_EMPLOYMENT", "EMPLOYMENT_DURATION", f">= {rule.minimum_employment_months} months", f"{months_hist} months",
            "PASS" if months_hist >= int(rule.minimum_employment_months) else "FAIL", f"customer_income_transactions + {policy_ref}",
        )
        if not income_hist["consistent"]:
            risk_flags.append(f"Income variation detected (min ₹{income_hist['min_monthly']:,.0f} vs max ₹{income_hist['max_monthly']:,.0f}).")

    # Stage 5: Creditworthiness & Trend
    if credit["latest_score"] is None:
        check("5_CREDIT", "MIN_CREDIT_SCORE", f">= {rule.minimum_credit_score}", "UNAVAILABLE", "UNVERIFIED", "credit_assessments")
    else:
        check(
            "5_CREDIT", "MIN_CREDIT_SCORE", f">= {rule.minimum_credit_score}",
            f"{credit['latest_score']}" + (f" (prev {credit['previous_score']})" if credit["previous_score"] else ""),
            "PASS" if credit["latest_score"] >= int(rule.minimum_credit_score) else "FAIL",
            f"credit_assessments.{credit['report_reference']}",
        )
        if credit["trend"] == "DETERIORATING":
            risk_flags.append(f"Deteriorating credit score trend ({credit['previous_score']} -> {credit['latest_score']}).")
        if credit["delinquent_accounts"] > 0:
            risk_flags.append(f"{credit['delinquent_accounts']} delinquent/written-off credit report account(s).")

    # Stage 6: Complete Repayment History Investigation
    if repayment["currently_overdue"] > 0:
        check(
            "6_REPAYMENT_HISTORY", "OVERDUE_OBLIGATIONS", "0 currently overdue installments",
            f"{repayment['currently_overdue']} overdue (₹{repayment['overdue_amount']:,.2f})",
            "FAIL", "repayment_schedule + loan_payments",
        )
        risk_flags.append(f"{repayment['currently_overdue']} currently overdue installment(s) totaling ₹{repayment['overdue_amount']:,.2f}.")
    else:
        check(
            "6_REPAYMENT_HISTORY", "OVERDUE_OBLIGATIONS", "0 currently overdue installments",
            "0 overdue", "PASS", "repayment_schedule",
        )

    if repayment["late_payments"] > 0 or repayment["failed_payment_attempts"] > 0:
        risk_flags.append(
            f"Repayment irregularities: {repayment['late_payments']} late payment(s), "
            f"{repayment['failed_payment_attempts']} failed auto-debit attempt(s), "
            f"₹{repayment['late_fees_total']:,.2f} late fees."
        )

    # Stage 7 & 8: Existing Debt Burden & Repayment Capacity (DTI)
    if monthly_income is None or monthly_income <= 0:
        dti_pct = None
        surplus = None
        check("8_CAPACITY", "MAX_DTI", f"<= {float(rule.max_dti_ratio_pct):.2f}%", "UNAVAILABLE", "UNVERIFIED", "customer_employment + loans")
    else:
        dti_pct = round((total_emi / monthly_income) * 100.0, 2)
        surplus = round(monthly_income - total_emi, 2)
        check(
            "8_CAPACITY", "MAX_DTI", f"<= {float(rule.max_dti_ratio_pct):.2f}%",
            f"{dti_pct:.2f}% (Existing ₹{existing_emi:,.2f} + Proposed ₹{proposed_emi:,.2f} / ₹{monthly_income:,.2f})",
            "PASS" if dti_pct <= float(rule.max_dti_ratio_pct) else "FAIL",
            f"loans + {policy_ref}",
        )

    # Stage 10-12: Document check ONLY after financial pre-screen
    missing_docs: list[dict[str, str]] = []
    available_docs: list[dict[str, str]] = []
    identity_note = "REAL_KYC_REQUIRED_IN_PRODUCTION"
    reqs = db.execute(
        text(
            "SELECT ldr.document_type_id, dt.document_name FROM loan_document_requirements ldr "
            "JOIN document_types dt ON ldr.document_type_id = dt.document_type_id "
            "WHERE ldr.loan_type = :lt AND ldr.is_mandatory = TRUE ORDER BY dt.document_name"
        ),
        {"lt": lt},
    ).fetchall()
    existing_docs = {
        r.document_type_id: r.verification_status
        for r in db.execute(
            text("SELECT document_type_id, verification_status FROM customer_documents WHERE customer_id = :cid AND is_active = TRUE"),
            {"cid": customer_id},
        ).fetchall()
    }
    alias = {
        "PAN": "DT_PAN", "PAN_CARD": "DT_PAN", "DT_PAN": "DT_PAN",
        "AADHAAR": "DT_AADHAAR", "AADHAAR_CARD": "DT_AADHAAR", "DT_AADHAAR": "DT_AADHAAR",
        "SALARY_SLIP": "DT_SALARY_SLIP", "DT_SALARY_SLIP": "DT_SALARY_SLIP",
        "BANK_STATEMENT": "DT_BANK_STMT", "DT_BANK_STMT": "DT_BANK_STMT",
        "EMPLOYMENT_PROOF": "DT_EMP_PROOF", "DT_EMP_PROOF": "DT_EMP_PROOF",
        "FORM_16": "DT_FORM_16", "DT_FORM_16": "DT_FORM_16",
        "VEHICLE_QUOTATION": "DT_VEH_QUOTE", "DT_VEH_QUOTE": "DT_VEH_QUOTE",
    }
    for u in db.execute(
        text(
            "SELECT document_type, verification_status FROM uploaded_documents "
            "WHERE customer_id = :cid AND upload_status = 'UPLOADED' "
            "AND verification_status IN ('AVAILABLE_AND_VERIFIED', 'VERIFIED', 'TEST_ONLY_UNVERIFIED')"
        ),
        {"cid": customer_id},
    ).fetchall():
        existing_docs.setdefault(alias.get(u.document_type.upper(), u.document_type.upper()), u.verification_status)

    for r in reqs:
        if r.document_type_id == "DT_FORM_16" and lt == "PERSONAL" and requested_amount < 500000:
            continue
        if r.document_type_id in existing_docs:
            v = existing_docs[r.document_type_id]
            available_docs.append({"document_type_id": r.document_type_id, "document_name": r.document_name, "status": v})
            if v == "TEST_ONLY_UNVERIFIED":
                identity_note = "identity verification unavailable - test document"
        else:
            missing_docs.append({"document_type_id": r.document_type_id, "document_name": r.document_name})

    # Strict Final Outcome Decision Tree (deterministic — LLM cannot override!)
    if failed_conditions:
        assessment_status = "INELIGIBLE"
        manager_required = False
        next_action = "Decline/stop application at financial pre-screen. Do NOT request document uploads."
        doc_request_allowed = False
    elif unverified_conditions:
        assessment_status = "INSUFFICIENT_INFORMATION"
        manager_required = False
        next_action = "Obtain missing mandatory financial/credit information before proceeding."
        doc_request_allowed = False
    elif risk_flags:
        assessment_status = "HIGH_RISK_MANUAL_REVIEW"
        manager_required = True
        next_action = "Route to Bank Manager for manual repayment-risk review (do not auto-approve)."
        doc_request_allowed = False
    elif missing_docs:
        assessment_status = "CONDITIONALLY_ELIGIBLE"
        manager_required = False
        next_action = f"Request missing mandatory document(s): {', '.join(m['document_name'] for m in missing_docs)}"
        doc_request_allowed = True
    else:
        assessment_status = "ELIGIBLE_FOR_FORMAL_REVIEW"
        manager_required = True
        next_action = "Prepare formal loan proposal and submit for Bank Manager approval (never auto-approve)."
        doc_request_allowed = False

    # Also build UI-compatible checks list
    all_checks = [
        {"rule": c["rule"], "required": c["required"], "actual": c["actual"], "passed": c["outcome"] == "PASS", "outcome": c["outcome"], "source": c["source"]}
        for c in (passed_conditions + failed_conditions + unverified_conditions)
    ]

    return {
        "customer_id": customer_id,
        "loan_type": lt,
        "requested_amount": requested_amount,
        "requested_tenure_months": requested_tenure_months,
        "interest_rate_pct": rate,
        "estimated_emi": proposed_emi,
        "existing_monthly_emi": existing_emi,
        "existing_outstanding_balance": existing_balance,
        "debt_to_income_ratio": dti_pct,
        "repayment_capacity": {"monthly_income": monthly_income, "total_emi": total_emi, "monthly_surplus": surplus},
        "income_history_summary": income_hist,
        "credit_investigation": credit,
        "repayment_history_summary": repayment,
        "existing_loans": [
            {"loan_id": l.loan_id, "loan_type": l.loan_type, "emi": float(l.emi_amount), "balance": float(l.outstanding_balance)}
            for l in loans
        ],
        "assessment_status": assessment_status,
        "financial_eligibility": "ELIGIBLE" if not failed_conditions and not unverified_conditions else ("INELIGIBLE" if failed_conditions else "INSUFFICIENT_INFORMATION"),
        "checks": all_checks,
        "passed_conditions": passed_conditions,
        "failed_conditions": failed_conditions,
        "unverified_conditions": unverified_conditions,
        "risk_flags": risk_flags,
        "document_completeness": "COMPLETE" if not missing_docs else "PENDING_DOCUMENTS",
        "available_documents": available_docs,
        "missing_documents": missing_docs,
        "doc_request_allowed": doc_request_allowed,
        "identity_verification": identity_note,
        "policy_references": [policy_ref],
        "manager_approval_required": manager_required,
        "recommended_next_action": next_action,
    }
