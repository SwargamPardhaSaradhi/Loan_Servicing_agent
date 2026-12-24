"""
Agent 2 — Customer & Loan Agent
Structured, read-only, parameterized MySQL retrieval scoped strictly to the
authenticated customer_id. Records actual SQL (masked), duration, tables, and rows.
"""

from __future__ import annotations

import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

ALLOWED_TABLES = frozenset({
    "customers",
    "customer_employment",
    "customer_income_transactions",
    "loan_applications",
    "loans",
    "repayment_schedule",
    "loan_payments",
    "loan_transactions",
    "credit_assessments",
    "credit_report_accounts",
    "document_types",
    "loan_document_requirements",
    "customer_documents",
    "uploaded_documents",
    "loan_eligibility_rules",
    "customer_consents",
    "audit_logs",
    "policy_documents",
    "policy_evaluation_results",
})


def _serialize(obj: Any) -> Any:
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return float(obj)
    return obj


def _rows_to_dicts(rows) -> list[dict[str, Any]]:
    return [{k: _serialize(v) for k, v in r._mapping.items()} for r in rows]


def _run_select(
    db: Session,
    table_label: str,
    sql_str: str,
    params: dict[str, Any],
    display_sql: str,
    query_log: list[dict[str, Any]],
    limit: int = 50,
) -> list[dict[str, Any]]:
    if table_label not in ALLOWED_TABLES:
        raise ValueError(f"Disallowed table access: {table_label}")
    t0 = time.perf_counter()
    rows = db.execute(text(sql_str), params).fetchmany(limit)
    ms = int((time.perf_counter() - t0) * 1000)
    data = _rows_to_dicts(rows)
    query_log.append(
        {
            "table": table_label,
            "sql": display_sql,
            "status": "COMPLETED",
            "duration_ms": ms,
            "row_count": len(data),
            "sample_rows": data[:5],
        }
    )
    return data


def run_customer_loan_agent(
    db: Session,
    customer_id: str,
    tasks: list[str],
    loan_type: str | None = None,
) -> dict[str, Any]:
    """Execute read-only retrieval tasks strictly scoped to `customer_id`."""
    t_start = time.perf_counter()
    query_log: list[dict[str, Any]] = []
    tables_accessed: list[str] = []
    payload: dict[str, Any] = {"customer_id": customer_id}

    def need(t: str) -> bool:
        return t in tasks or "ALL" in tasks

    # Always retrieve core profile when Agent 2 runs
    if need("PROFILE") or need("ELIGIBILITY") or not tasks:
        tables_accessed.append("customers")
        rows = _run_select(
            db,
            "customers",
            "SELECT customer_id, full_name, date_of_birth, city, state, customer_status "
            "FROM customers WHERE customer_id = :cid",
            {"cid": customer_id},
            "SELECT customer_id, full_name, date_of_birth, city, state, customer_status FROM customers WHERE customer_id = :masked_customer_id",
            query_log,
            limit=1,
        )
        payload["profile"] = rows[0] if rows else None

    if need("EMPLOYMENT") or need("PROFILE") or need("ELIGIBILITY"):
        tables_accessed.append("customer_employment")
        emp_rows = _run_select(
            db,
            "customer_employment",
            "SELECT employment_id, employment_type, employer_name, monthly_income, employment_start_date, "
            "work_experience_years, salary_credit_day, employment_status "
            "FROM customer_employment WHERE customer_id = :cid AND employment_status = 'ACTIVE'",
            {"cid": customer_id},
            "SELECT employment_id, employment_type, employer_name, monthly_income, employment_start_date, employment_status FROM customer_employment WHERE customer_id = :masked_customer_id AND employment_status = 'ACTIVE'",
            query_log,
            limit=5,
        )
        payload["employment"] = emp_rows[0] if emp_rows else None

    if need("INCOME") or need("ELIGIBILITY"):
        tables_accessed.append("customer_income_transactions")
        inc = _run_select(
            db,
            "customer_income_transactions",
            "SELECT COUNT(*) AS months_recorded, MIN(transaction_date) AS first_date, "
            "MAX(transaction_date) AS latest_date, SUM(amount) AS total_credited, AVG(amount) AS avg_monthly "
            "FROM customer_income_transactions "
            "WHERE customer_id = :cid AND transaction_type = 'SALARY_CREDIT' AND transaction_status = 'CREDITED'",
            {"cid": customer_id},
            "SELECT COUNT(*) AS months_recorded, MIN(transaction_date), MAX(transaction_date), SUM(amount), AVG(amount) FROM customer_income_transactions WHERE customer_id = :masked_customer_id",
            query_log,
            limit=1,
        )
        payload["income_summary"] = inc[0] if inc else None

    if need("CREDIT") or need("ELIGIBILITY"):
        tables_accessed.append("credit_assessments")
        ca = _run_select(
            db,
            "credit_assessments",
            "SELECT assessment_id, credit_score, credit_bureau, assessment_date, score_valid_until, report_reference, assessment_notes "
            "FROM credit_assessments WHERE customer_id = :cid ORDER BY assessment_date DESC LIMIT 3",
            {"cid": customer_id},
            "SELECT assessment_id, credit_score, assessment_date, report_reference FROM credit_assessments WHERE customer_id = :masked_customer_id ORDER BY assessment_date DESC LIMIT 3",
            query_log,
            limit=3,
        )
        payload["credit_assessments"] = ca

    if need("LOANS") or need("PAYMENTS") or need("EMI_MODIFICATION") or need("ELIGIBILITY"):
        tables_accessed.append("loans")
        payload["loans"] = _run_select(
            db,
            "loans",
            "SELECT loan_id, application_id, loan_type, principal_amount, interest_rate, tenure_months, "
            "emi_amount, outstanding_balance, loan_start_date, maturity_date, loan_status "
            "FROM loans WHERE customer_id = :cid ORDER BY loan_start_date DESC",
            {"cid": customer_id},
            "SELECT loan_id, loan_type, principal_amount, interest_rate, tenure_months, emi_amount, outstanding_balance, loan_status FROM loans WHERE customer_id = :masked_customer_id",
            query_log,
            limit=10,
        )

    if need("APPLICATIONS") or need("ELIGIBILITY") or need("DOCUMENTS"):
        tables_accessed.append("loan_applications")
        payload["loan_applications"] = _run_select(
            db,
            "loan_applications",
            "SELECT application_id, loan_type, requested_amount, requested_tenure_months, application_date, "
            "application_status, purpose, decision_date, rejection_reason "
            "FROM loan_applications WHERE customer_id = :cid ORDER BY application_date DESC",
            {"cid": customer_id},
            "SELECT application_id, loan_type, requested_amount, requested_tenure_months, application_status FROM loan_applications WHERE customer_id = :masked_customer_id",
            query_log,
            limit=10,
        )

    if need("PAYMENTS") or need("LOANS") or need("EMI_MODIFICATION"):
        tables_accessed.append("repayment_schedule")
        payload["overdue_installments"] = _run_select(
            db,
            "repayment_schedule",
            "SELECT rs.schedule_id, rs.loan_id, rs.installment_number, rs.due_date, rs.total_due, rs.amount_paid, rs.payment_status, rs.paid_date "
            "FROM repayment_schedule rs JOIN loans l ON rs.loan_id = l.loan_id "
            "WHERE l.customer_id = :cid AND rs.payment_status = 'OVERDUE' ORDER BY rs.due_date",
            {"cid": customer_id},
            "SELECT rs.installment_number, rs.due_date, rs.total_due, rs.payment_status FROM repayment_schedule rs JOIN loans l ON rs.loan_id = l.loan_id WHERE l.customer_id = :masked_customer_id AND rs.payment_status = 'OVERDUE'",
            query_log,
            limit=24,
        )
        payload["next_due"] = _run_select(
            db,
            "repayment_schedule",
            "SELECT rs.loan_id, rs.installment_number, rs.due_date, rs.total_due, rs.payment_status "
            "FROM repayment_schedule rs JOIN loans l ON rs.loan_id = l.loan_id "
            "WHERE l.customer_id = :cid AND rs.payment_status = 'PENDING' ORDER BY rs.due_date ASC LIMIT 1",
            {"cid": customer_id},
            "SELECT rs.loan_id, rs.installment_number, rs.due_date, rs.total_due FROM repayment_schedule rs JOIN loans l ON rs.loan_id = l.loan_id WHERE l.customer_id = :masked_customer_id AND rs.payment_status = 'PENDING' ORDER BY rs.due_date ASC LIMIT 1",
            query_log,
            limit=1,
        )
        rem_cnt = _run_select(
            db,
            "repayment_schedule",
            "SELECT rs.loan_id, COUNT(*) AS remaining_installments "
            "FROM repayment_schedule rs JOIN loans l ON rs.loan_id = l.loan_id "
            "WHERE l.customer_id = :cid AND rs.payment_status IN ('PENDING', 'OVERDUE', 'PARTIALLY_PAID') "
            "GROUP BY rs.loan_id",
            {"cid": customer_id},
            "SELECT rs.loan_id, COUNT(*) AS remaining_installments FROM repayment_schedule rs JOIN loans l ON rs.loan_id = l.loan_id WHERE l.customer_id = :masked_customer_id GROUP BY rs.loan_id",
            query_log,
            limit=5,
        )
        payload["remaining_installments"] = rem_cnt

        tables_accessed.append("loan_payments")
        payload["payments"] = _run_select(
            db,
            "loan_payments",
            "SELECT lp.payment_id, lp.loan_id, lp.payment_date, lp.payment_amount, lp.payment_method, lp.payment_status, lp.payment_reference, lp.failure_reason "
            "FROM loan_payments lp JOIN loans l ON lp.loan_id = l.loan_id "
            "WHERE l.customer_id = :cid ORDER BY lp.payment_date DESC LIMIT 12",
            {"cid": customer_id},
            "SELECT lp.payment_date, lp.payment_amount, lp.payment_method, lp.payment_status, lp.failure_reason FROM loan_payments lp JOIN loans l ON lp.loan_id = l.loan_id WHERE l.customer_id = :masked_customer_id ORDER BY lp.payment_date DESC LIMIT 12",
            query_log,
            limit=12,
        )

        tables_accessed.append("loan_transactions")
        payload["late_fees"] = _run_select(
            db,
            "loan_transactions",
            "SELECT lt.transaction_id, lt.loan_id, lt.transaction_type, lt.amount, lt.transaction_date, lt.description "
            "FROM loan_transactions lt JOIN loans l ON lt.loan_id = l.loan_id "
            "WHERE l.customer_id = :cid AND lt.transaction_type = 'LATE_FEE' ORDER BY lt.transaction_date DESC",
            {"cid": customer_id},
            "SELECT lt.transaction_type, lt.amount, lt.transaction_date, lt.description FROM loan_transactions lt JOIN loans l ON lt.loan_id = l.loan_id WHERE l.customer_id = :masked_customer_id AND lt.transaction_type = 'LATE_FEE'",
            query_log,
            limit=12,
        )

    if need("DOCUMENTS") or need("ELIGIBILITY"):
        tables_accessed.append("customer_documents")
        payload["customer_documents"] = _run_select(
            db,
            "customer_documents",
            "SELECT cd.document_id, cd.document_type_id, dt.document_name, cd.document_reference_number, "
            "cd.file_name, cd.issue_date, cd.document_period, cd.expiry_date, cd.verification_status "
            "FROM customer_documents cd JOIN document_types dt ON cd.document_type_id = dt.document_type_id "
            "WHERE cd.customer_id = :cid AND cd.is_active = TRUE ORDER BY dt.document_name",
            {"cid": customer_id},
            "SELECT dt.document_name, cd.document_reference_number, cd.verification_status, cd.expiry_date FROM customer_documents cd JOIN document_types dt ON cd.document_type_id = dt.document_type_id WHERE cd.customer_id = :masked_customer_id AND cd.is_active = TRUE",
            query_log,
            limit=30,
        )
        tables_accessed.append("uploaded_documents")
        payload["uploaded_documents"] = _run_select(
            db,
            "uploaded_documents",
            "SELECT document_id, document_type, original_filename, upload_status, verification_status, uploaded_at, verification_notes "
            "FROM uploaded_documents WHERE customer_id = :cid ORDER BY uploaded_at DESC",
            {"cid": customer_id},
            "SELECT document_id, document_type, upload_status, verification_status, uploaded_at FROM uploaded_documents WHERE customer_id = :masked_customer_id ORDER BY uploaded_at DESC",
            query_log,
            limit=20,
        )
        if loan_type:
            tables_accessed.append("loan_document_requirements")
            payload["document_requirements"] = _run_select(
                db,
                "loan_document_requirements",
                "SELECT ldr.document_type_id, dt.document_name, ldr.is_mandatory, ldr.trigger_condition, ldr.validity_days "
                "FROM loan_document_requirements ldr JOIN document_types dt ON ldr.document_type_id = dt.document_type_id "
                "WHERE ldr.loan_type = :lt ORDER BY ldr.is_mandatory DESC, dt.document_name",
                {"lt": loan_type.upper()},
                "SELECT dt.document_name, ldr.is_mandatory, ldr.trigger_condition FROM loan_document_requirements ldr JOIN document_types dt ON ldr.document_type_id = dt.document_type_id WHERE ldr.loan_type = :loan_type",
                query_log,
                limit=20,
            )

    if need("ELIGIBILITY"):
        tables_accessed.append("loan_eligibility_rules")
        payload["eligibility_rules"] = _run_select(
            db,
            "loan_eligibility_rules",
            "SELECT rule_id, loan_type, minimum_income, minimum_credit_score, minimum_employment_months, max_dti_ratio_pct, minimum_age, maximum_age, minimum_tenure, maximum_tenure "
            "FROM loan_eligibility_rules WHERE is_active = TRUE",
            {},
            "SELECT rule_id, loan_type, minimum_income, minimum_credit_score, max_dti_ratio_pct FROM loan_eligibility_rules WHERE is_active = TRUE",
            query_log,
            limit=5,
        )
        tables_accessed.append("policy_evaluation_results")
        payload["policy_evaluations"] = _run_select(
            db,
            "policy_evaluation_results",
            "SELECT rule_id, policy_id, required_condition, actual_value, evaluation_result, explanation, recommended_next_action "
            "FROM policy_evaluation_results WHERE customer_id = :cid ORDER BY rule_id",
            {"cid": customer_id},
            "SELECT rule_id, policy_id, required_condition, actual_value, evaluation_result FROM policy_evaluation_results WHERE customer_id = :masked_customer_id",
            query_log,
            limit=30,
        )

    total_ms = int((time.perf_counter() - t_start) * 1000)
    return {
        "agent": "Customer & Loan Agent (Agent 2)",
        "tasks_executed": tasks,
        "tables_accessed": sorted(set(tables_accessed)),
        "queries_executed": query_log,
        "duration_ms": total_ms,
        "data": payload,
    }
