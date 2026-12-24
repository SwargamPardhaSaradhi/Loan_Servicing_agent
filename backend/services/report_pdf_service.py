"""
Comprehensive Bank Manager Underwriting Dossier & PDF Report Generator.
Uses PyMuPDF (fitz.Story) to render multi-page, styled A4 banking PDF reports
backed by live MySQL records, strict deterministic underwriting, and ChromaDB
policy PDF citations.
"""

from __future__ import annotations

import html
import io
import json
from datetime import datetime
from pathlib import Path
from typing import Any

MANAGER_REPORTS_DIR = Path(__file__).resolve().parents[2] / "storage" / "manager_reports"


def save_dossier_pdf(dossier: dict[str, Any], filename: str) -> str:
    """Render and persist a dossier PDF on disk inside storage/manager_reports/."""
    MANAGER_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = "".join(ch for ch in filename if ch.isalnum() or ch in ("_", "-", ".")).strip(".")
    if not safe_name.lower().endswith(".pdf"):
        safe_name += ".pdf"
    out_path = MANAGER_REPORTS_DIR / safe_name
    pdf_bytes = render_dossier_pdf(dossier)
    out_path.write_bytes(pdf_bytes)
    return str(out_path)

import fitz
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.rag.retrieval import retrieve_policy_passages
from backend.services.underwriting_service import run_strict_underwriting


def _esc(val: Any) -> str:
    if val is None or val == "":
        return "—"
    return html.escape(str(val))


def _inr(val: Any) -> str:
    try:
        return f"Rs. {float(val):,.2f}"
    except Exception:
        return "—"


def _build_rationale_points(
    customer_name: str,
    customer_id: str,
    uw: dict[str, Any],
    emp: dict[str, Any],
    income_rows: list[dict[str, Any]],
    docs: list[dict[str, Any]],
    uploads: list[dict[str, Any]],
    policy_clauses: list[dict[str, Any]],
) -> list[str]:
    """Return crisp, scannable bullet points (never a giant paragraph) for UI & PDF."""
    status = uw["assessment_status"]
    rep = uw["repayment_history_summary"]
    cred = uw["credit_investigation"]
    cap = uw["repayment_capacity"]
    lt = uw["loan_type"]
    amt = uw["requested_amount"]
    ten = uw["requested_tenure_months"]
    emi = uw["estimated_emi"]
    dti = uw["debt_to_income_ratio"]

    doc_names = ", ".join(d["document_name"] for d in docs) or "None on file"
    up_names = ", ".join(u["original_filename"] for u in uploads) or "None"
    pol_ids = ", ".join(sorted({f"{p.get('policy_id', 'POL')} v{p.get('version', '1.0')}" for p in policy_clauses})) or "Configured Policy Rules"

    pts: list[str] = [
        f"Verdict ({status.replace('_', ' ')}): Evaluated {customer_name} ({customer_id}) for a {lt} Loan of {_inr(amt)} over {ten} months at {uw['interest_rate_pct']}% p.a. (Est. EMI {_inr(emi)}/mo).",
        f"Credit Profile: Score {cred['latest_score']} (trend: {cred['trend']}; delinquent bureau accounts: {cred['delinquent_accounts']}).",
        f"Income & Employment: {_inr(emp.get('monthly_income'))}/mo at {emp.get('employer_name') or 'recorded employer'} with {len(income_rows)} verified monthly salary-credit record(s).",
        f"Debt Burden & Surplus: Existing EMIs {_inr(uw['existing_monthly_emi'])}/mo; post-loan DTI {dti}%; net monthly surplus {_inr(cap['monthly_surplus'])}.",
        f"Repayment Track Record: {rep['paid_on_time']}/{rep['total_installments_due']} on-time, {rep['late_payments']} late, {rep['failed_payment_attempts']} failed debit(s), {rep['currently_overdue']} overdue ({_inr(rep['overdue_amount'])}), late fees {_inr(rep['late_fees_total'])}.",
    ]

    if status == "INELIGIBLE":
        fails = "; ".join(
            f"{c['rule'].replace('_', ' ').title()} (actual: {c['actual']}, req: {c['required']})"
            for c in uw["failed_conditions"]
        )
        pts.append(f"Mandatory Failures: {fails}.")
        if uw["risk_flags"]:
            pts.append(f"Additional Risk Flags: {'; '.join(uw['risk_flags'])}.")
        pts.append("Recommendation: DECLINE under standard policy unless a documented manager exception is recorded.")
    elif status == "HIGH_RISK_MANUAL_REVIEW":
        pts.append(f"Risk Flags Triggered: {'; '.join(uw['risk_flags']) or 'Elevated repayment risk'}.")
        pts.append("Recommendation: Manual Bank Manager review required; do NOT auto-approve.")
    elif status == "CONDITIONALLY_ELIGIBLE":
        miss = ", ".join(m["document_name"] for m in uw["missing_documents"])
        pts.append(f"Missing Mandatory Documents: {miss}.")
        pts.append("Recommendation: Financially eligible; hold final sanction until missing documents are verified.")
    elif status == "INSUFFICIENT_INFORMATION":
        miss_f = ", ".join(c["rule"].replace("_", " ").title() for c in uw["unverified_conditions"])
        pts.append(f"Unavailable Data: {miss_f}. Collect verified records before issuing a decision.")
    else:
        pts.append("Eligibility Outcome: All mandatory financial, repayment-history, policy, and document checks PASSED.")
        pts.append("Recommendation: Predicted ELIGIBLE — ready for final Bank Manager sanction decision.")

    pts.append(f"Documents on File: {doc_names} (Additional uploads: {up_names}).")
    pts.append(f"Policy Citations Reviewed: {pol_ids}. Identity Note: {uw['identity_verification']}.")
    return pts


def _build_narrative(
    customer_name: str,
    customer_id: str,
    uw: dict[str, Any],
    emp: dict[str, Any],
    income_rows: list[dict[str, Any]],
    docs: list[dict[str, Any]],
    uploads: list[dict[str, Any]],
    policy_clauses: list[dict[str, Any]],
) -> str:
    return "\n".join(
        f"• {p}"
        for p in _build_rationale_points(customer_name, customer_id, uw, emp, income_rows, docs, uploads, policy_clauses)
    )


def build_customer_dossier(
    db: Session,
    customer_id: str,
    loan_type: str = "PERSONAL",
    requested_amount: float = 500000.0,
    requested_tenure_months: int = 36,
    application_id: str | None = None,
    approval_request_id: str | None = None,
) -> dict[str, Any]:
    """Assemble a complete, audit-ready underwriting dossier from live MySQL + ChromaDB."""
    cust = db.execute(
        text(
            "SELECT customer_id, full_name, date_of_birth, phone_number, email, address, city, state, postal_code, customer_status "
            "FROM customers WHERE customer_id = :cid"
        ),
        {"cid": customer_id},
    ).fetchone()
    if not cust:
        raise ValueError(f"Customer {customer_id} not found.")

    emp_row = db.execute(
        text(
            "SELECT employment_type, employer_name, monthly_income, employment_start_date, work_experience_years, salary_credit_day, employment_status "
            "FROM customer_employment WHERE customer_id = :cid ORDER BY (employment_status = 'ACTIVE') DESC, employment_start_date DESC LIMIT 1"
        ),
        {"cid": customer_id},
    ).fetchone()
    emp = dict(emp_row._mapping) if emp_row else {}
    if emp.get("employment_start_date"):
        emp["employment_start_date"] = emp["employment_start_date"].isoformat()
    if emp.get("monthly_income") is not None:
        emp["monthly_income"] = float(emp["monthly_income"])
    if emp.get("work_experience_years") is not None:
        emp["work_experience_years"] = float(emp["work_experience_years"])

    income_rows = [
        {
            "income_date": r.transaction_date.isoformat() if r.transaction_date else None,
            "income_type": r.transaction_type,
            "amount": float(r.amount),
            "employer_name": emp.get("employer_name"),
            "reference_number": r.transaction_reference,
        }
        for r in db.execute(
            text(
                "SELECT transaction_date, transaction_type, amount, transaction_reference "
                "FROM customer_income_transactions WHERE customer_id = :cid ORDER BY transaction_date DESC LIMIT 12"
            ),
            {"cid": customer_id},
        ).fetchall()
    ]

    credit_rows = [
        {
            "assessment_id": r.assessment_id,
            "credit_score": int(r.credit_score),
            "credit_bureau": r.credit_bureau,
            "assessment_date": r.assessment_date.isoformat() if r.assessment_date else None,
            "report_reference": r.report_reference,
            "assessment_notes": r.assessment_notes,
        }
        for r in db.execute(
            text(
                "SELECT assessment_id, credit_score, credit_bureau, assessment_date, report_reference, assessment_notes "
                "FROM credit_assessments WHERE customer_id = :cid ORDER BY assessment_date DESC LIMIT 5"
            ),
            {"cid": customer_id},
        ).fetchall()
    ]

    bureau_accounts = [
        {
            "account_type": r.account_type,
            "lender_name": r.lender_name,
            "outstanding_balance": float(r.outstanding_balance),
            "monthly_obligation": float(r.monthly_obligation),
            "account_status": r.account_status,
            "payment_history_summary": r.payment_history_summary,
        }
        for r in db.execute(
            text(
                "SELECT cra.account_type, cra.lender_name, cra.outstanding_balance, cra.monthly_obligation, "
                "cra.account_status, cra.payment_history_summary "
                "FROM credit_report_accounts cra "
                "JOIN credit_assessments ca ON cra.assessment_id = ca.assessment_id "
                "WHERE ca.customer_id = :cid ORDER BY ca.assessment_date DESC LIMIT 10"
            ),
            {"cid": customer_id},
        ).fetchall()
    ]

    loan_rows = [
        {
            "loan_id": r.loan_id,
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
        for r in db.execute(
            text(
                "SELECT loan_id, loan_type, principal_amount, interest_rate, tenure_months, emi_amount, "
                "outstanding_balance, loan_start_date, maturity_date, loan_status "
                "FROM loans WHERE customer_id = :cid ORDER BY loan_start_date DESC"
            ),
            {"cid": customer_id},
        ).fetchall()
    ]

    payment_rows = [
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
        for r in db.execute(
            text(
                "SELECT lp.payment_id, lp.loan_id, lp.payment_date, lp.payment_amount, lp.payment_method, "
                "lp.payment_status, lp.payment_reference, lp.failure_reason "
                "FROM loan_payments lp JOIN loans l ON lp.loan_id = l.loan_id "
                "WHERE l.customer_id = :cid ORDER BY lp.payment_date DESC LIMIT 20"
            ),
            {"cid": customer_id},
        ).fetchall()
    ]

    tx_rows = [
        {
            "transaction_id": r.transaction_id,
            "loan_id": r.loan_id,
            "transaction_type": r.transaction_type,
            "amount": float(r.amount),
            "transaction_date": r.transaction_date.isoformat() if r.transaction_date else None,
            "transaction_status": r.transaction_status,
            "description": r.description,
        }
        for r in db.execute(
            text(
                "SELECT lt.transaction_id, lt.loan_id, lt.transaction_type, lt.amount, lt.transaction_date, "
                "lt.transaction_status, lt.description "
                "FROM loan_transactions lt JOIN loans l ON lt.loan_id = l.loan_id "
                "WHERE l.customer_id = :cid ORDER BY lt.transaction_date DESC LIMIT 20"
            ),
            {"cid": customer_id},
        ).fetchall()
    ]

    doc_rows = [
        {
            "document_id": r.document_id,
            "document_name": r.document_name,
            "document_category": r.document_category,
            "original_filename": r.file_name,
            "verification_status": r.verification_status,
            "expiry_date": r.expiry_date.isoformat() if r.expiry_date else None,
        }
        for r in db.execute(
            text(
                "SELECT cd.document_id, dt.document_name, dt.document_category, cd.file_name, "
                "cd.verification_status, cd.expiry_date "
                "FROM customer_documents cd JOIN document_types dt ON cd.document_type_id = dt.document_type_id "
                "WHERE cd.customer_id = :cid AND cd.is_active = TRUE ORDER BY dt.document_category, dt.document_name"
            ),
            {"cid": customer_id},
        ).fetchall()
    ]

    upload_rows = [
        {
            "upload_id": r.document_id,
            "document_type_id": r.document_type,
            "original_filename": r.original_filename,
            "verification_status": r.verification_status,
            "uploaded_at": r.uploaded_at.isoformat() if r.uploaded_at else None,
        }
        for r in db.execute(
            text(
                "SELECT document_id, document_type, original_filename, verification_status, uploaded_at "
                "FROM uploaded_documents WHERE customer_id = :cid ORDER BY uploaded_at DESC LIMIT 15"
            ),
            {"cid": customer_id},
        ).fetchall()
    ]

    uw = run_strict_underwriting(db, customer_id, loan_type, requested_amount, requested_tenure_months)

    try:
        rag = retrieve_policy_passages(
            f"{loan_type} loan eligibility income credit score DTI repayment history mandatory documents",
            loan_type=loan_type,
            top_k=5,
        )
        policy_clauses = rag.get("passages", []) if isinstance(rag, dict) else []
    except Exception:
        policy_clauses = []

    rationale_points = _build_rationale_points(
        cust.full_name, cust.customer_id, uw, emp, income_rows, doc_rows, upload_rows, policy_clauses
    )
    narrative = "\n".join(f"• {p}" for p in rationale_points)

    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "application_id": application_id,
        "approval_request_id": approval_request_id,
        "customer": {
            "customer_id": cust.customer_id,
            "full_name": cust.full_name,
            "date_of_birth": cust.date_of_birth.isoformat() if cust.date_of_birth else None,
            "phone_number": cust.phone_number,
            "email": cust.email,
            "address": f"{cust.address}, {cust.city}, {cust.state} - {cust.postal_code}",
            "city": cust.city,
            "state": cust.state,
            "customer_status": cust.customer_status,
        },
        "employment": emp,
        "income_history": income_rows,
        "credit_assessments": credit_rows,
        "bureau_accounts": bureau_accounts,
        "existing_loans": loan_rows,
        "payment_history": payment_rows,
        "transaction_ledger": tx_rows,
        "customer_documents": doc_rows,
        "uploaded_documents": upload_rows,
        "underwriting": uw,
        "policy_clauses": policy_clauses,
        "rationale_points": rationale_points,
        "narrative_rationale": narrative,
    }


def render_dossier_pdf(dossier: dict[str, Any]) -> bytes:
    """Render a comprehensive underwriting dossier dictionary into a styled multi-page A4 PDF."""
    c = dossier["customer"]
    emp = dossier["employment"]
    uw = dossier["underwriting"]
    rep = uw["repayment_history_summary"]
    cap = uw["repayment_capacity"]
    status = uw["assessment_status"]

    color_map = {
        "ELIGIBLE_FOR_FORMAL_REVIEW": "#166534",
        "CONDITIONALLY_ELIGIBLE": "#92400e",
        "HIGH_RISK_MANUAL_REVIEW": "#9a3412",
        "INELIGIBLE": "#991b1b",
        "INSUFFICIENT_INFORMATION": "#374151",
    }
    bg_map = {
        "ELIGIBLE_FOR_FORMAL_REVIEW": "#dcfce7",
        "CONDITIONALLY_ELIGIBLE": "#fef3c7",
        "HIGH_RISK_MANUAL_REVIEW": "#ffedd5",
        "INELIGIBLE": "#fee2e2",
        "INSUFFICIENT_INFORMATION": "#f3f4f6",
    }
    badge_fg = color_map.get(status, "#1e3a8a")
    badge_bg = bg_map.get(status, "#dbeafe")

    rationale_pts = dossier.get("rationale_points") or [
        ln.lstrip("• ").strip() for ln in (dossier.get("narrative_rationale") or "").splitlines() if ln.strip()
    ]
    rationale_html = "".join(f"<li>{_esc(p)}</li>" for p in rationale_pts)

    total_debt = cap.get(
        "total_monthly_obligation",
        cap.get("total_proposed_obligations", float(uw["existing_monthly_emi"] or 0) + float(uw["estimated_emi"] or 0)),
    )

    checks_rows = "".join(
        f"<tr style='background-color:{'#ffffff' if idx % 2 == 0 else '#f8fafc'}'>"
        f"<td width='22%'><strong>{_esc(ch['rule'].replace('_', ' ').title())}</strong></td>"
        f"<td width='19%'>{_esc(ch['required'])}</td>"
        f"<td width='24%'>{_esc(ch['actual'])}</td>"
        f"<td width='13%' style='font-weight:bold;color:{'#166534' if ch['outcome']=='PASS' else ('#991b1b' if ch['outcome']=='FAIL' else '#92400e')}'>{_esc(ch['outcome'])}</td>"
        f"<td width='22%'>{_esc(ch['source'])}</td>"
        f"</tr>"
        for idx, ch in enumerate(uw.get("checks", []))
    )

    income_html = "".join(
        f"<tr style='background-color:{'#ffffff' if idx % 2 == 0 else '#f8fafc'}'>"
        f"<td width='20%'>{_esc(r['income_date'])}</td><td width='25%'>{_esc(r['income_type'])}</td>"
        f"<td width='22%'>{_inr(r['amount'])}</td><td width='33%'>{_esc(r['reference_number'])}</td></tr>"
        for idx, r in enumerate(dossier["income_history"][:12])
    ) or "<tr><td colspan='4'>No salary credit records found.</td></tr>"

    loans_html = "".join(
        f"<tr style='background-color:{'#ffffff' if idx % 2 == 0 else '#f8fafc'}'>"
        f"<td>{_esc(l['loan_id'])}</td><td>{_esc(l['loan_type'])}</td><td>{_inr(l['principal_amount'])}</td>"
        f"<td>{_esc(l['interest_rate'])}%</td><td>{_inr(l['emi_amount'])}</td><td>{_inr(l['outstanding_balance'])}</td><td>{_esc(l['loan_status'])}</td></tr>"
        for idx, l in enumerate(dossier["existing_loans"])
    ) or "<tr><td colspan='7'>No existing approved loans on file.</td></tr>"

    pay_html = "".join(
        f"<tr style='background-color:{'#ffffff' if idx % 2 == 0 else '#f8fafc'}'>"
        f"<td>{_esc(p['payment_date'])}</td><td>{_esc(p['loan_id'])}</td><td>{_inr(p['payment_amount'])}</td>"
        f"<td>{_esc(p['payment_method'])}</td><td>{_esc(p['payment_status'])}</td><td>{_esc(p['failure_reason'] or 'On-time / Cleared')}</td></tr>"
        for idx, p in enumerate(dossier["payment_history"][:15])
    ) or "<tr><td colspan='6'>No loan payment records on file.</td></tr>"

    tx_html = "".join(
        f"<tr style='background-color:{'#ffffff' if idx % 2 == 0 else '#f8fafc'}'>"
        f"<td>{_esc(t['transaction_date'])}</td><td>{_esc(t['transaction_type'])}</td><td>{_inr(t['amount'])}</td>"
        f"<td>{_esc(t['transaction_status'])}</td><td>{_esc(t['description'])}</td></tr>"
        for idx, t in enumerate(dossier["transaction_ledger"][:15])
    ) or "<tr><td colspan='5'>No posted financial transactions on file.</td></tr>"

    all_docs = [
        (d["document_name"], d["document_category"], d["original_filename"], d["verification_status"], d["expiry_date"])
        for d in dossier["customer_documents"]
    ] + [
        (f"Uploaded: {u['document_type_id']}", "CUSTOMER_UPLOAD", u["original_filename"], u["verification_status"], (u["uploaded_at"] or "")[:10])
        for u in dossier["uploaded_documents"]
    ]
    docs_html = "".join(
        f"<tr style='background-color:{'#ffffff' if idx % 2 == 0 else '#f8fafc'}'>"
        f"<td>{_esc(row[0])}</td><td>{_esc(row[1])}</td><td>{_esc(row[2])}</td><td>{_esc(row[3])}</td><td>{_esc(row[4])}</td></tr>"
        for idx, row in enumerate(all_docs)
    ) or "<tr><td colspan='5'>No documents on file.</td></tr>"

    missing_html = (
        "<ul>" + "".join(f"<li><strong>{_esc(m['document_name'])}</strong> ({_esc(m['document_type_id'])})</li>" for m in uw.get("missing_documents", [])) + "</ul>"
        if uw.get("missing_documents")
        else "<p>All mandatory documents are present.</p>"
    )

    policy_html = "".join(
        f"<table style='margin:6px 0;'><tr><td style='background-color:#f8fafc;border-left:3px solid #1d4ed8;padding:6px 9px;'>"
        f"<strong>{_esc(p.get('policy_id'))} v{_esc(p.get('version'))} — Page {_esc(p.get('page_number'))} · {_esc(p.get('section'))}</strong><br/>"
        f"{_esc((p.get('text') or '')[:420])}</td></tr></table>"
        for p in dossier.get("policy_clauses", [])[:4]
    ) or "<p>Configured MySQL eligibility rules applied (ChromaDB policy excerpt unavailable).</p>"

    html_doc = f"""
    <html>
    <head>
      <style>
        body {{ font-family: Helvetica, Arial, sans-serif; font-size: 8.5pt; color: #1e293b; line-height: 1.42; }}
        h2 {{ font-size: 10.5pt; color: #0f172a; border-bottom: 1.2px solid #cbd5e1; padding-bottom: 3px; margin: 12px 0 6px 0; }}
        p {{ margin: 4px 0; }}
        ul {{ margin: 4px 0 8px 16px; padding: 0; }}
        li {{ margin: 3px 0; }}
        table {{ width: 100%; border-collapse: collapse; margin: 5px 0 9px 0; font-size: 7.8pt; }}
        th {{ background-color: #1e293b; color: #ffffff; text-align: left; padding: 5px 6px; border: 0.5px solid #1e293b; font-weight: bold; }}
        td {{ padding: 4.5px 6px; border: 0.5px solid #cbd5e1; vertical-align: top; }}
        .kpi-label {{ font-size: 7pt; color: #64748b; text-transform: uppercase; }}
        .kpi-val {{ font-size: 10pt; font-weight: bold; color: #0f172a; }}
        .footer {{ font-size: 7.2pt; color: #64748b; margin-top: 14px; border-top: 0.6px solid #cbd5e1; padding-top: 5px; }}
      </style>
    </head>
    <body>
      <table style='margin:0 0 8px 0;'>
        <tr>
          <td style='background-color:#0f172a;color:#ffffff;padding:12px 14px;border:none;'>
            <div style='font-size:13.5pt;font-weight:bold;color:#ffffff;'>BANK MANAGER UNDERWRITING &amp; CUSTOMER REPORT</div>
            <div style='font-size:8pt;color:#cbd5e1;margin-top:3px;'>
              Customer: {_esc(c['full_name'])} ({_esc(c['customer_id'])}) &nbsp;|&nbsp;
              Application: {_esc(dossier.get('application_id') or 'On-Demand Review')} &nbsp;|&nbsp;
              Approval Ref: {_esc(dossier.get('approval_request_id') or '—')} &nbsp;|&nbsp;
              Generated: {_esc(dossier['generated_at'])}
            </div>
          </td>
        </tr>
      </table>

      <table style='margin:0 0 10px 0;'>
        <tr>
          <td style='background-color:{badge_bg};color:{badge_fg};border:1.2px solid {badge_fg};padding:8px 12px;'>
            <strong>UNDERWRITING VERDICT: {_esc(status.replace('_', ' '))}</strong><br/>
            Product: {_esc(uw['loan_type'])} Loan &nbsp;|&nbsp;
            Amount: {_inr(uw['requested_amount'])} &nbsp;|&nbsp;
            Tenure: {_esc(uw['requested_tenure_months'])} months &nbsp;|&nbsp;
            Rate: {_esc(uw['interest_rate_pct'])}% p.a. &nbsp;|&nbsp;
            Est. EMI: {_inr(uw['estimated_emi'])}/mo
          </td>
        </tr>
      </table>

      <table>
        <tr>
          <td width='25%' style='background-color:#f8fafc;text-align:center;padding:6px;'><span class='kpi-label'>Credit Score</span><br/><span class='kpi-val'>{_esc(uw['credit_investigation']['latest_score'])}</span></td>
          <td width='25%' style='background-color:#f8fafc;text-align:center;padding:6px;'><span class='kpi-label'>Monthly Income</span><br/><span class='kpi-val'>{_inr(cap['monthly_income'])}</span></td>
          <td width='25%' style='background-color:#f8fafc;text-align:center;padding:6px;'><span class='kpi-label'>Post-Loan DTI</span><br/><span class='kpi-val'>{_esc(uw['debt_to_income_ratio'])}%</span></td>
          <td width='25%' style='background-color:#f8fafc;text-align:center;padding:6px;'><span class='kpi-label'>Monthly Surplus</span><br/><span class='kpi-val'>{_inr(cap['monthly_surplus'])}</span></td>
        </tr>
      </table>

      <h2>1. Key Assessment Points &amp; AI Eligibility Prediction</h2>
      <ul>{rationale_html}</ul>

      <h2>2. Customer Profile &amp; Employment Summary</h2>
      <table>
        <tr><th width='20%'>Field</th><th width='30%'>Value</th><th width='20%'>Field</th><th width='30%'>Value</th></tr>
        <tr><td>Full Name</td><td>{_esc(c['full_name'])}</td><td>Customer ID</td><td>{_esc(c['customer_id'])}</td></tr>
        <tr style='background-color:#f8fafc;'><td>Date of Birth</td><td>{_esc(c['date_of_birth'])}</td><td>Account Status</td><td>{_esc(c['customer_status'])}</td></tr>
        <tr><td>Email</td><td>{_esc(c['email'])}</td><td>Phone (Synthetic)</td><td>{_esc(c['phone_number'])}</td></tr>
        <tr style='background-color:#f8fafc;'><td>Address</td><td colspan='3'>{_esc(c['address'])}</td></tr>
        <tr><td>Employer</td><td>{_esc(emp.get('employer_name'))}</td><td>Employment Type</td><td>{_esc(emp.get('employment_type'))}</td></tr>
        <tr style='background-color:#f8fafc;'><td>Monthly Income</td><td>{_inr(emp.get('monthly_income'))}</td><td>Work Experience</td><td>{_esc(emp.get('work_experience_years'))} years</td></tr>
      </table>

      <h2>3. Strict Policy-by-Policy Compliance Matrix</h2>
      <table>
        <tr><th width='22%'>Rule</th><th width='19%'>Required</th><th width='24%'>Actual Value</th><th width='13%'>Outcome</th><th width='22%'>Source</th></tr>
        {checks_rows}
      </table>

      <h2>4. Repayment Capacity &amp; Debt-to-Income Breakdown</h2>
      <table>
        <tr><th width='25%'>Metric</th><th width='25%'>Value</th><th width='25%'>Metric</th><th width='25%'>Value</th></tr>
        <tr><td>Monthly Income</td><td>{_inr(cap['monthly_income'])}</td><td>Existing Active EMIs</td><td>{_inr(uw['existing_monthly_emi'])}</td></tr>
        <tr style='background-color:#f8fafc;'><td>Proposed Loan EMI</td><td>{_inr(uw['estimated_emi'])}</td><td>Total Debt Obligation</td><td>{_inr(total_debt)}</td></tr>
        <tr><td>Post-Loan DTI Ratio</td><td>{_esc(uw['debt_to_income_ratio'])}%</td><td>Net Monthly Surplus</td><td>{_inr(cap['monthly_surplus'])}</td></tr>
      </table>

      <h2>5. Credit Assessment &amp; Existing Loans Summary</h2>
      <ul>
        <li><strong>Credit Score (Synthetic):</strong> {_esc(uw['credit_investigation']['latest_score'])} (Previous: {_esc(uw['credit_investigation'].get('previous_score'))}, Trend: {_esc(uw['credit_investigation']['trend'])}, Delinquent Bureau Accounts: {_esc(uw['credit_investigation']['delinquent_accounts'])}).</li>
        <li><strong>Repayment Track Record:</strong> {rep['paid_on_time']}/{rep['total_installments_due']} on-time · {rep['late_payments']} late · {rep['failed_payment_attempts']} failed auto-debits · {rep['currently_overdue']} overdue ({_inr(rep['overdue_amount'])}) · Late fees {_inr(rep['late_fees_total'])} · Trend: {_esc(rep['trend'])}.</li>
      </ul>
      <table>
        <tr><th>Loan ID</th><th>Type</th><th>Principal</th><th>Rate</th><th>EMI</th><th>Outstanding</th><th>Status</th></tr>
        {loans_html}
      </table>

      <h2>6. Salary Credit History (Last 12 Months)</h2>
      <table>
        <tr><th width='20%'>Date</th><th width='25%'>Type</th><th width='22%'>Amount</th><th width='33%'>Reference</th></tr>
        {income_html}
      </table>

      <h2>7. Recent Loan Payment Attempts</h2>
      <table>
        <tr><th>Date</th><th>Loan ID</th><th>Amount</th><th>Method</th><th>Status</th><th>Reason / Outcome</th></tr>
        {pay_html}
      </table>

      <h2>9. Posted Financial Transaction Ledger</h2>
      <table>
        <tr><th>Date</th><th>Type</th><th>Amount</th><th>Status</th><th>Description</th></tr>
        {tx_html}
      </table>

      <h2>10. Customer &amp; Uploaded Documents Inventory</h2>
      <table>
        <tr><th>Document</th><th>Category</th><th>Filename</th><th>Verification Status</th><th>Expiry / Date</th></tr>
        {docs_html}
      </table>
      <p><strong>Missing Mandatory Documents:</strong></p>
      {missing_html}
      <p><em>Identity Verification Notice: {_esc(uw['identity_verification'])}</em></p>

      <h2>11. Policy PDF Evidence &amp; Clauses Cited (ChromaDB RAG)</h2>
      {policy_html}

      <div class='footer'>
        Confidential — Internal Bank Manager Review Only. Synthetic demonstration dataset.
        This report is generated deterministically from live MySQL records and policy PDF citations.
        The AI agent never auto-approves loans; final sanction authority rests with the Bank Manager.
      </div>
    </body>
    </html>
    """

    buf = io.BytesIO()
    writer = fitz.DocumentWriter(buf)
    mediabox = fitz.paper_rect("a4")
    margin = 30
    where = mediabox + (margin, margin, -margin, -margin)
    story = fitz.Story(html=html_doc)
    more = True
    while more:
        device = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(device)
        writer.end_page()
    writer.close()
    return buf.getvalue()
