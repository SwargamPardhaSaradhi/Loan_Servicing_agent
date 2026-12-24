"""
Agent 4 — Loan Servicing Agent
Handles:
- AVAILABLE_LOANS: Presents ALL 3 loan products (Personal, Vehicle, Home) grounded in
  Agent 3 ChromaDB policy PDFs + DB `loan_eligibility_rules`, plus LOAN_TYPE_SELECTION widget.
- NEW_LOAN_APPLICATION: Full multi-turn autonomous flow:
  loan_type → requested_amount → requested_tenure → eligibility + ALL missing documents
  (DOCUMENT_UPLOAD widget) → LOAN_PROPOSAL (Confirm & Submit to Bank Manager).
- EMI_MODIFICATION, TOP_UP_INFO, DOCUMENT_CHECK, FAILED_PAYMENT_EXPLANATION,
  PAYMENT_HISTORY, EXISTING_LOANS, POLICY_AND_ELIGIBILITY, PROFILE_QUERY.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from backend.agents.llm_client import invoke_llm
from backend.services.emi_calculator import build_loan_proposal, calculate_emi_modification, recommend_emi_options
from backend.services.underwriting_service import run_strict_underwriting

SERVICING_SYSTEM_PROMPT = """You are Agent 4 — the Autonomous Loan Servicing Agent.
Rules:
1. Answer ONLY using the verified facts provided. Never invent balances, scores, dates, or policy rules.
2. Give a MODERATE response: clear, balanced, and easy to read (about 4–8 concise sentences or bullets — never too short, never overly verbose).
3. Keep financial eligibility, document completeness, identity verification, and formal Bank Manager approval separate.
4. For test identity documents marked TEST_ONLY_UNVERIFIED, briefly note: 'identity verification unavailable - test document'.
5. Never claim a loan or modification is APPROVED unless the database explicitly shows APPROVED.
6. Reply in friendly plain English (NEVER output raw JSON). Use ₹ for INR amounts."""


def _parse_amount(text: str) -> float | None:
    m = re.search(r"₹?\s*([\d,]+(?:\.\d+)?)\s*(lakhs?|lacs?|l|crores?|cr|k)?\b", text.lower())
    if not m:
        return None
    val = float(m.group(1).replace(",", ""))
    unit = m.group(2) or ""
    if unit.startswith("cr"):
        val *= 10000000
    elif unit.startswith(("lakh", "lac")) or unit == "l":
        val *= 100000
    elif unit == "k":
        val *= 1000
    return val if val >= 10000 else None


MANAGER_ANALYST_SYSTEM_PROMPT = """You are a read-only Bank Manager Customer Intelligence Analyst.
Rules:
1. You are speaking to the BANK MANAGER, NOT the customer. Refer to the customer in third person (he/she/they or by name).
2. Answer strictly using the verified MySQL, document, and policy facts provided. Never invent numbers, dates, or statuses.
3. STRICTLY READ-ONLY: NEVER offer, suggest, ask, or initiate taking a loan, applying for a loan, uploading documents, or changing an EMI.
4. Answer precisely what the Bank Manager asked (profile, employment, income history, credit score & trend, payment/repayment history, late fees, documents, or eligibility rationale).
5. Give a clear, balanced, factual briefing (about 5-10 concise sentences or bullet points) in plain English. NEVER output raw JSON. Use ₹ for INR amounts.
6. For any test identity document marked TEST_ONLY_UNVERIFIED, note: 'identity verification unavailable - test document'."""


def run_loan_servicing_agent(
    db: Session,
    customer_id: str,
    user_message: str,
    intent: str,
    loan_type: str | None,
    requested_amount: float | None,
    requested_tenure: int | None,
    proposed_emi: float | None,
    agent2_data: dict[str, Any],
    agent3_result: dict[str, Any],
    viewer_role: str = "CUSTOMER",
) -> dict[str, Any]:
    data = agent2_data.get("data", {})
    loans = data.get("loans") or []
    active_loan = next((l for l in loans if l.get("loan_status") == "ACTIVE"), None)
    rules = data.get("eligibility_rules") or []

    # --- 0. STRICT BANK MANAGER READ-ONLY MODE (zero loan-taking / application / upload prompts) ---
    if viewer_role == "BANK_MANAGER":
        prof = data.get("profile") or {}
        emp = data.get("employment") or {}
        inc_s = data.get("income_summary") or {}
        ca_list = data.get("credit_assessments") or []
        ca0 = ca_list[0] if ca_list else None
        ca_prev = ca_list[1] if len(ca_list) > 1 else None
        ov_list = data.get("overdue_installments") or []
        late_fees = data.get("late_fees") or []
        pays = data.get("payments") or []
        docs = data.get("customer_documents") or []
        uploads = data.get("uploaded_documents") or []
        apps = data.get("loan_applications") or []

        fact_lines = []
        if prof:
            fact_lines.append(
                f"Customer: {prof.get('full_name')} ({customer_id}), DOB: {prof.get('date_of_birth')}, "
                f"Location: {prof.get('city')}, {prof.get('state')}, Email: {prof.get('email')}, Status: {prof.get('customer_status')}"
            )
        if emp:
            fact_lines.append(
                f"Employment: {emp.get('employment_type')} at {emp.get('employer_name')}, "
                f"Monthly Income: ₹{float(emp.get('monthly_income') or 0):,.2f}, "
                f"Experience: {emp.get('work_experience_years')} yrs, Start Date: {emp.get('employment_start_date')}"
            )
        if inc_s:
            fact_lines.append(
                f"Income History: {inc_s.get('months_recorded', 0)} monthly salary-credit records "
                f"(avg ₹{float(inc_s.get('avg_income') or 0):,.2f}, latest {inc_s.get('latest_date')})"
            )
        if ca0:
            prev_txt = f" (previous: {ca_prev.get('credit_score')} on {ca_prev.get('assessment_date')})" if ca_prev else ""
            fact_lines.append(
                f"Credit Score (synthetic): {ca0.get('credit_score')} ({ca0.get('credit_bureau')}, "
                f"date: {ca0.get('assessment_date')}, ref: {ca0.get('report_reference')}){prev_txt}"
            )
        if loans:
            for l in loans:
                fact_lines.append(
                    f"Existing Loan {l['loan_id']} ({l['loan_type']}, {l['loan_status']}): "
                    f"Principal ₹{float(l['principal_amount']):,.2f}, Rate {l['interest_rate']}%, "
                    f"Tenure {l['tenure_months']}m, EMI ₹{float(l['emi_amount']):,.2f}, "
                    f"Outstanding ₹{float(l['outstanding_balance']):,.2f}"
                )
        else:
            fact_lines.append("Existing Approved Loans: None.")
        if pays:
            ok_c = sum(1 for p in pays if p["payment_status"] == "SUCCESS")
            fl_c = sum(1 for p in pays if p["payment_status"] == "FAILED")
            fact_lines.append(f"Payments Recorded: {len(pays)} total ({ok_c} SUCCESS, {fl_c} FAILED)")
            for fp in [p for p in pays if p["payment_status"] == "FAILED"][:4]:
                fact_lines.append(f"  - Failed payment {fp['payment_date']}: ₹{float(fp['payment_amount']):,.2f} ({fp['failure_reason']})")
        if ov_list:
            fact_lines.append(f"Currently Overdue Installments: {len(ov_list)}")
        if late_fees:
            fact_lines.append(f"Late Fees Recorded: {len(late_fees)} (total ₹{sum(float(f['amount']) for f in late_fees):,.2f})")
        if apps:
            for a in apps:
                fact_lines.append(
                    f"Loan Application {a['application_id']}: {a['loan_type']}, ₹{float(a['requested_amount']):,.2f}, "
                    f"{a['requested_tenure_months']}m, Status: {a['application_status']}"
                )
        fact_lines.append(f"Documents on File: {len(docs)} customer_documents, {len(uploads)} newly uploaded_documents")
        for df in (agent3_result.get("document_verification_findings") or [])[:10]:
            fact_lines.append(f"  - Doc {df['document_name']}: {df['verification_status']} ({df['note']})")
        if intent == "POLICY_AND_ELIGIBILITY":
            uw = run_strict_underwriting(db, customer_id, loan_type or "PERSONAL", 500000.0, 36)
            fact_lines.append(
                f"Deterministic Underwriting Check ({uw['loan_type']} sample ₹5,00,000/36m): "
                f"Status={uw['assessment_status']}, DTI={uw['debt_to_income_ratio']}%, "
                f"Est. EMI=₹{uw['estimated_emi']:,.2f}, Failed={[c['rule'] for c in uw['failed_conditions']]}, "
                f"Risk Flags={uw['risk_flags']}"
            )
            for p in (agent3_result.get("passages") or [])[:3]:
                fact_lines.append(f"Policy ({p['policy_id']} v{p['version']} p.{p['page_number']} {p['section']}): {p['text'][:320]}")

        facts_str = "\n".join(fact_lines)
        prompt = (
            f"Bank Manager Question about {prof.get('full_name', customer_id)} ({customer_id}): {user_message}\n\n"
            f"Verified Records:\n{facts_str}\n\n"
            "Provide a clear, factual read-only briefing answering ONLY the Bank Manager's question. "
            "Do NOT ask or suggest taking, applying for, or modifying a loan."
        )
        try:
            final_text = invoke_llm(MANAGER_ANALYST_SYSTEM_PROMPT, prompt, timeout_sec=45)
            if not final_text:
                raise ValueError("empty")
        except Exception:
            final_text = facts_str

        return {
            "agent": "Loan Servicing Agent (Agent 4 — Manager Intelligence)",
            "final_response": final_text,
            "ui_action": "TEXT",
            "action_data": {},
            "calculations": {},
            "requires_manager_approval": False,
            "next_workflow": None,
        }

    ui_action = "TEXT"
    action_data: dict[str, Any] = {}
    calculations: dict[str, Any] = {}
    requires_manager = False
    next_workflow: dict[str, Any] | None = None
    deterministic_summary = ""

    # --- 1. AVAILABLE_LOANS: Dynamically showcase ALL active loan products from MySQL `loan_eligibility_rules` ---
    if intent == "AVAILABLE_LOANS":
        rate_map = {"PERSONAL": "11.0% p.a.", "VEHICLE": "13.0% p.a.", "HOME": "8.50%–10.25% p.a."}
        active_rules = [r for r in rules if r.get("is_active", True)]
        lines = [f"Here are the **{len(active_rules)} loan products** currently available under our configured policies:\n"]
        options = []
        for r in active_rules:
            lt = r["loan_type"]
            m_rate = re.search(r"\[RATE:([\d.]+)%\]", str(r.get("rule_description") or ""))
            rate = f"{m_rate.group(1)}% p.a." if m_rate else rate_map.get(lt, "Indicative")
            nice_lt = lt.replace("_", " ").title()
            lines.append(
                f"• **{nice_lt} Loan** — Rate: {rate} | Tenure: {r['minimum_tenure']}–{r['maximum_tenure']} months | "
                f"Min Income: ₹{float(r['minimum_income']):,.0f}/mo | Min Credit Score: {r['minimum_credit_score']} | "
                f"Max DTI: {float(r['max_dti_ratio_pct']):.0f}%"
            )
            options.append(
                {
                    "value": lt,
                    "label": f"{nice_lt} Loan",
                    "description": f"{rate} · {r['minimum_tenure']}–{r['maximum_tenure']}m · Min ₹{float(r['minimum_income']):,.0f}/mo",
                }
            )
        lines.append("\nWould you like to apply for any of these loans?")
        ui_action = "TEXT"
        action_data = {}
        next_workflow = None  # Never force-start a loan application until user explicitly asks!
        deterministic_summary = "\n".join(lines)

    # --- 1b. EXISTING_LOANS: Answer strictly what the customer asked (no unsolicited loan pitch!) ---
    if intent == "EXISTING_LOANS":
        active_loans = [l for l in loans if l.get("loan_status") == "ACTIVE"]
        if not active_loans:
            apps = data.get("loan_applications") or []
            if apps:
                app_lines = [
                    f"• `{a['application_id']}` ({a['loan_type']} Loan) — ₹{float(a['requested_amount']):,.0f} for {a['requested_tenure_months']}m · Status: **{a['application_status']}**"
                    for a in apps
                ]
                deterministic_summary = "You do not have any active approved loans right now. Your loan application(s):\n" + "\n".join(app_lines)
            else:
                deterministic_summary = "You do not currently have any active loans or loan applications."
        else:
            rem_map = {r["loan_id"]: r["remaining_installments"] for r in (data.get("remaining_installments") or [])}
            ov_list = data.get("overdue_installments") or []
            nd = (data.get("next_due") or [None])[0]
            loan_lines = ["Here is your currently active loan information:\n"]
            for l in active_loans:
                rem = rem_map.get(l["loan_id"], "—")
                loan_lines.append(
                    f"• **Loan `{l['loan_id']}` ({l['loan_type']} Loan — `{l['loan_status']}`)**\n"
                    f"  Principal: ₹{float(l['principal_amount']):,.2f} | Interest Rate: {l['interest_rate']}% p.a. | Tenure: {l['tenure_months']} months\n"
                    f"  Monthly EMI: **₹{float(l['emi_amount']):,.2f}** | Outstanding Balance: **₹{float(l['outstanding_balance']):,.2f}** | Remaining Installments: **{rem}**"
                )
                if nd and nd.get("loan_id") == l["loan_id"]:
                    loan_lines.append(f"  Next Due Date: **{nd['due_date']}** (Installment #{nd['installment_number']}, ₹{float(nd['total_due']):,.2f})")
            if ov_list:
                loan_lines.append(f"  Overdue Installments: **{len(ov_list)}** overdue")
            deterministic_summary = "\n".join(loan_lines)
        return {
            "agent": "Loan Servicing Agent (Agent 4)",
            "final_response": deterministic_summary,
            "ui_action": "TEXT",
            "action_data": {},
            "calculations": {},
            "requires_manager_approval": False,
            "next_workflow": None,
        }

    # --- 1c. POLICY_AND_ELIGIBILITY: Full proof-backed strict Underwriting Report (1 or all 3 products) ---
    if intent == "POLICY_AND_ELIGIBILITY":
        targets = (
            [(loan_type, requested_amount or (2000000.0 if loan_type == "HOME" else 500000.0), requested_tenure or (240 if loan_type == "HOME" else 36))]
            if loan_type
            else [
                ("PERSONAL", 500000.0, 36),
                ("VEHICLE", 500000.0, 48),
                ("HOME", 2000000.0, 240),
            ]
        )
        reports = [run_strict_underwriting(db, customer_id, lt, amt, ten) for lt, amt, ten in targets]
        prof = data.get("profile") or {}
        emp = data.get("employment") or {}
        inc_s = data.get("income_summary") or {}
        r0 = reports[0]
        rep = r0["repayment_history_summary"]
        cred = r0["credit_investigation"]

        lines = [
            f"**Eligibility Summary — {prof.get('full_name', customer_id)} (`{customer_id}`)**",
            f"• **Income:** ₹{float(emp.get('monthly_income', 0)):,.2f}/mo ({emp.get('employer_name', '—')}, {inc_s.get('months_recorded', 0)} months recorded)",
            f"• **Credit Score:** **{cred['latest_score']}**"
            + (f" (prev {cred['previous_score']}, **{cred['trend']}**)" if cred.get("previous_score") else f" (**{cred['trend']}**)"),
            (
                f"• **Repayments:** {rep['paid_on_time']}/{rep['total_installments_due']} on-time · "
                f"{rep['late_payments']} late · {rep['failed_payment_attempts']} failed · "
                f"{rep['currently_overdue']} overdue"
                if rep["total_installments_due"] > 0
                else "• **Repayments:** No existing loan repayment history."
            ),
            f"• **Existing EMIs:** ₹{r0['existing_monthly_emi']:,.2f}/mo across {len(r0['existing_loans'])} active loan(s)",
            "\nSee the compact eligibility table below for each loan product:",
        ]

        return {
            "agent": "Loan Servicing Agent (Agent 4)",
            "final_response": "\n".join(lines),
            "ui_action": "ELIGIBILITY_REPORT",
            "action_data": {
                "customer_id": customer_id,
                "customer_name": prof.get("full_name", customer_id),
                "reports": reports,
                "repayment_history": rep,
                "credit_investigation": cred,
            },
            "calculations": {
                uw["loan_type"]: {
                    "assessment_status": uw["assessment_status"],
                    "estimated_emi": uw["estimated_emi"],
                    "dti_ratio_pct": uw["debt_to_income_ratio"],
                    "monthly_surplus": uw["repayment_capacity"]["monthly_surplus"],
                }
                for uw in reports
            },
            "requires_manager_approval": False,
            "next_workflow": None,
        }

    # --- 2. NEW_LOAN_APPLICATION: Autonomous step-by-step flow with persisted workflow state ---
    elif intent == "NEW_LOAN_APPLICATION":
        if not loan_type:
            ui_action = "LOAN_TYPE_SELECTION"
            rate_map = {"PERSONAL": "11% p.a.", "VEHICLE": "13% p.a.", "HOME": "9.25% p.a."}
            dyn_opts = []
            for r in rules:
                if not r.get("is_active", True):
                    continue
                lt = r["loan_type"]
                m_rate = re.search(r"\[RATE:([\d.]+)%\]", str(r.get("rule_description") or ""))
                rate = f"{m_rate.group(1)}% p.a." if m_rate else rate_map.get(lt, "Indicative")
                nice_lt = lt.replace("_", " ").title()
                dyn_opts.append({
                    "value": lt,
                    "label": f"{nice_lt} Loan",
                    "description": f"{r['minimum_tenure']}–{r['maximum_tenure']}m · indicative {rate}",
                })
            if not dyn_opts:
                dyn_opts = [
                    {"value": "PERSONAL", "label": "Personal Loan", "description": "Unsecured, 12–60 months, indicative 11% p.a."},
                    {"value": "VEHICLE", "label": "Vehicle Loan", "description": "Secured auto loan, 12–84 months, indicative 13% p.a."},
                    {"value": "HOME", "label": "Home Loan", "description": "Secured housing loan, 36–360 months, indicative 9.25% p.a."},
                ]
            action_data = {"options": dyn_opts}
            next_workflow = {"flow": "NEW_LOAN", "step": "LOAN_TYPE"}
            deterministic_summary = "Sure! Which type of loan would you like to apply for? Please choose one below."
        elif not requested_amount:
            ui_action = "AMOUNT_INPUT"
            action_data = {"loan_type": loan_type, "min": 50000, "max": 10000000, "step": 10000}
            next_workflow = {"flow": "NEW_LOAN", "loan_type": loan_type, "step": "AMOUNT"}
            deterministic_summary = f"Great choice — **{loan_type.title()} Loan**. How much loan amount (in ₹) would you like to request?"
        elif not requested_tenure:
            ui_action = "TENURE_INPUT"
            max_t = {"PERSONAL": 60, "VEHICLE": 84, "HOME": 360}.get(loan_type, 60)
            opts = [12, 24, 36, 48, 60] if loan_type != "HOME" else [60, 120, 180, 240, 360]
            if loan_type == "VEHICLE":
                opts = [12, 24, 36, 48, 60, 72, 84]
            action_data = {"loan_type": loan_type, "requested_amount": requested_amount, "min": 12, "max": max_t, "options": opts}
            next_workflow = {"flow": "NEW_LOAN", "loan_type": loan_type, "requested_amount": requested_amount, "step": "TENURE"}
            deterministic_summary = f"Got it! What repayment tenure (in months) would you prefer for your **₹{requested_amount:,.0f} {loan_type.title()} Loan**?"
        else:
            # STRICT 12-STAGE DETERMINISTIC UNDERWRITING (LLM cannot override!)
            uw = run_strict_underwriting(db, customer_id, loan_type, requested_amount, requested_tenure)
            calculations = build_loan_proposal(requested_amount, uw["interest_rate_pct"], requested_tenure)
            status_code = uw["assessment_status"]
            rep = uw["repayment_history_summary"]
            cap = uw["repayment_capacity"]
            cred = uw["credit_investigation"]

            check_lines = [
                f"{c['outcome']} · {c['rule'].replace('_', ' ').title()}: {c['actual']} (req: {c['required']})"
                for c in uw["checks"]
            ]

            rep_summary = (
                f"Repayment History: {rep['paid_on_time']}/{rep['total_installments_due']} on-time · "
                f"{rep['late_payments']} late · {rep['failed_payment_attempts']} failed attempts · "
                f"{rep['currently_overdue']} overdue (Trend: {rep['trend']})"
                if rep["total_installments_due"] > 0
                else "Repayment History: No existing loan history."
            )

            # Outcome A: INELIGIBLE -> STOP immediately, do NOT ask for documents!
            if status_code == "INELIGIBLE":
                ui_action = "ELIGIBILITY_RESULT"
                requires_manager = False
                next_workflow = None
                failed_names = ", ".join(c["rule"].replace("_", " ").title() for c in uw["failed_conditions"])
                deterministic_summary = (
                    f"**Underwriting Status: `INELIGIBLE`**\n"
                    f"Before asking for any documents, I ran a strict financial pre-screen for a "
                    f"**₹{requested_amount:,.0f} {loan_type.title()} Loan ({requested_tenure}m @ {uw['interest_rate_pct']}%, Est. EMI ₹{calculations['estimated_emi']:,.2f}/mo)**.\n\n"
                    f"**Failed Mandatory Condition(s):** {failed_names}\n"
                    + "\n".join(f"• {ln}" for ln in check_lines)
                    + f"\n• {rep_summary}"
                    + (f"\n• Risk Flags: {'; '.join(uw['risk_flags'])}" if uw["risk_flags"] else "")
                    + "\n\n**You do NOT need to upload any documents for this request.**"
                )
                action_data = {
                    "loan_type": loan_type,
                    "requested_amount": requested_amount,
                    "requested_tenure_months": requested_tenure,
                    "proposal": calculations,
                    "underwriting": uw,
                    "eligibility": uw,
                    "options": [
                        {"value": "PERSONAL", "label": "Personal Loan"},
                        {"value": "VEHICLE", "label": "Vehicle Loan"},
                        {"value": "HOME", "label": "Home Loan"},
                    ],
                }

            # Outcome B: INSUFFICIENT_INFORMATION -> Never invent a failure
            elif status_code == "INSUFFICIENT_INFORMATION":
                ui_action = "ELIGIBILITY_RESULT"
                requires_manager = False
                next_workflow = None
                missing_fields = ", ".join(c["rule"].replace("_", " ").title() for c in uw["unverified_conditions"])
                deterministic_summary = (
                    f"**Underwriting Status: `INSUFFICIENT_INFORMATION`**\n"
                    f"Mandatory information is unavailable in your records: **{missing_fields}**.\n"
                    "We cannot mark you eligible or ineligible until this information is available."
                )
                action_data = {"loan_type": loan_type, "underwriting": uw, "eligibility": uw}

            # Outcome C: HIGH_RISK_MANUAL_REVIEW -> Do NOT auto-approve, route for risk review
            elif status_code == "HIGH_RISK_MANUAL_REVIEW":
                ui_action = "ELIGIBILITY_RESULT"
                requires_manager = True
                next_workflow = None
                deterministic_summary = (
                    f"**Underwriting Status: `HIGH_RISK_MANUAL_REVIEW`**\n"
                    f"You met the basic mandatory thresholds, but the underwriting investigation identified risk flag(s):\n"
                    + "\n".join(f"• {rf}" for rf in uw["risk_flags"])
                    + f"\n• {rep_summary}"
                    + f"\n• Credit Trend: {cred['trend']} (Score: {cred['latest_score']})"
                    + "\n\nThis application **cannot be automatically approved** and requires manual Bank Manager review."
                )
                action_data = {"loan_type": loan_type, "proposal": calculations, "underwriting": uw, "eligibility": uw}

            # Outcome D: CONDITIONALLY_ELIGIBLE -> Passed ALL financial + risk checks; NOW ask ONLY for missing docs!
            elif status_code == "CONDITIONALLY_ELIGIBLE":
                first_missing = uw["missing_documents"][0]
                ui_action = "DOCUMENT_UPLOAD"
                requires_manager = False
                next_workflow = {
                    "flow": "NEW_LOAN",
                    "loan_type": loan_type,
                    "requested_amount": requested_amount,
                    "requested_tenure": requested_tenure,
                    "step": "DOCUMENTS",
                }
                missing_list = ", ".join(m["document_name"] for m in uw["missing_documents"])
                avail_list = ", ".join(d["document_name"] for d in uw["available_documents"]) or "None"
                deterministic_summary = (
                    f"**Underwriting Status: `CONDITIONALLY_ELIGIBLE`**\n"
                    f"You **PASSED** the strict financial pre-screen for **₹{requested_amount:,.0f} {loan_type.title()} Loan ({requested_tenure}m @ {uw['interest_rate_pct']}%)**!\n"
                    f"• Est. EMI: **₹{calculations['estimated_emi']:,.2f}/mo** · DTI: **{uw['debt_to_income_ratio']}%** · Surplus: **₹{cap['monthly_surplus']:,.2f}/mo**\n"
                    f"• {rep_summary}\n"
                    + "\n".join(f"• {ln}" for ln in check_lines)
                    + f"\n\n• Reusable Docs on File: {avail_list} · Identity: *{uw['identity_verification']}*\n"
                    f"**Next Step — Upload Missing Mandatory Document(s):** {missing_list}"
                )
                action_data = {
                    "document_type": first_missing["document_type_id"],
                    "document_name": first_missing["document_name"],
                    "missing_documents": uw["missing_documents"],
                    "available_documents": uw["available_documents"],
                    "required": True,
                    "accepted_formats": ["pdf", "jpg", "jpeg", "png"],
                    "loan_type": loan_type,
                    "requested_amount": requested_amount,
                    "requested_tenure_months": requested_tenure,
                    "underwriting": uw,
                    "eligibility": uw,
                    "proposal": calculations,
                }

            # Outcome E: ELIGIBLE_FOR_FORMAL_REVIEW -> All financial + risk + doc checks pass -> Manager Approval
            else:
                ui_action = "LOAN_PROPOSAL"
                requires_manager = True
                next_workflow = None
                deterministic_summary = (
                    f"**Underwriting Status: `ELIGIBLE_FOR_FORMAL_REVIEW`**\n"
                    f"All mandatory financial, repayment-history, policy, and document checks **PASSED**!\n"
                    f"• Principal: **₹{requested_amount:,.0f}** | Tenure: **{requested_tenure}m** | Rate: **{uw['interest_rate_pct']}% p.a.**\n"
                    f"• Est. EMI: **₹{calculations['estimated_emi']:,.2f}/mo** | DTI: **{uw['debt_to_income_ratio']}%** | Surplus: **₹{cap['monthly_surplus']:,.2f}/mo**\n"
                    f"• {rep_summary}\n"
                    f"• Identity Check: *{uw['identity_verification']}*\n\n"
                    "Please review and click **Confirm & Submit for Manager Approval** below (never auto-approved)."
                )
                action_data = {
                    "loan_type": loan_type,
                    "requested_amount": requested_amount,
                    "requested_tenure_months": requested_tenure,
                    "proposal": calculations,
                    "underwriting": uw,
                    "eligibility": uw,
                    "requires_manager_approval": True,
                }

    # --- 3. EMI_MODIFICATION: Exact comparison OR smart Increase/Decrease recommendations ---
    elif intent == "EMI_MODIFICATION":
        if not active_loan:
            deterministic_summary = "You do not currently have an active loan account eligible for monthly EMI changes."
        else:
            cur_emi = float(active_loan["emi_amount"])
            out_bal = float(active_loan["outstanding_balance"])
            rate = float(active_loan["interest_rate"])
            rem_list = data.get("remaining_installments") or []
            rem_tenure = int(rem_list[0]["remaining_installments"]) if rem_list else int(active_loan["tenure_months"])
            emp = data.get("employment") or {}
            monthly_income = float(emp.get("monthly_income") or 0)
            other_emis = sum(float(l["emi_amount"]) for l in loans if l.get("loan_status") == "ACTIVE" and l["loan_id"] != active_loan["loan_id"])
            ov_cnt = len(data.get("overdue_installments") or [])
            rules_list = data.get("eligibility_rules") or []
            matched_rule = next((r for r in rules_list if r["loan_type"] == active_loan["loan_type"]), None)
            max_dti = float(matched_rule["max_dti_ratio_pct"]) if matched_rule else 50.0

            explicit_num = proposed_emi or _parse_amount(user_message)
            if explicit_num:
                try:
                    calculations = calculate_emi_modification(out_bal, rate, cur_emi, rem_tenure, explicit_num)
                    ui_action = "EMI_MODIFICATION"
                    requires_manager = True
                    action_data = {
                        "loan_id": active_loan["loan_id"],
                        "comparison": calculations,
                        "requires_manager_approval": True,
                    }
                    direction = "Increasing" if explicit_num > cur_emi else "Decreasing"
                    impact_lbl = (
                        f"saves ~**₹{calculations['estimated_interest_savings']:,.2f}** ({calculations['months_saved']} months earlier)"
                        if explicit_num > cur_emi
                        else f"adds ~**₹{abs(calculations['estimated_interest_savings']):,.2f}** interest (extends to {calculations['revised_tenure_months']}m)"
                    )
                    deterministic_summary = (
                        f"**{direction} EMI on `{active_loan['loan_id']}`** (Balance: ₹{out_bal:,.2f}, Rate: {rate}% unchanged):\n"
                        f"• ₹{cur_emi:,.2f} → **₹{explicit_num:,.2f}/mo** | Tenure: {rem_tenure}m → **{calculations['revised_tenure_months']}m** | Impact: {impact_lbl}.\n"
                        "Please confirm below to submit this estimate for Bank Manager approval."
                    )
                except ValueError as exc:
                    ui_action = "ERROR"
                    deterministic_summary = str(exc)
            else:
                recs = recommend_emi_options(out_bal, rate, cur_emi, rem_tenure, monthly_income, other_emis, max_dti)
                calculations = recs
                ui_action = "EMI_OPTIONS"
                requires_manager = False
                action_data = {
                    "loan_id": active_loan["loan_id"],
                    "recommendations": recs,
                    "overdue_count": ov_cnt,
                }
                lines = [
                    f"**Recommended Monthly EMI Options — `{active_loan['loan_id']}` ({active_loan['loan_type']} Loan)**",
                    f"Current EMI: **₹{cur_emi:,.2f}/mo** · Outstanding Balance: **₹{out_bal:,.2f}** · Remaining: **{rem_tenure}m** · Safe DTI Ceiling: **{max_dti:.0f}%** (up to **₹{recs['max_safe_emi']:,.2f}/mo**).",
                ]
                if ov_cnt > 0:
                    lines.append(f"⚠️ Note: You currently have **{ov_cnt} overdue installment(s)** — clearing them first improves approval chances.")
                if recs["increase_options"]:
                    lines.append("\n**To Increase EMI (Pay Off Faster & Save Interest):**")
                    for o in recs["increase_options"]:
                        lines.append(f"• {o['label']}: **₹{o['proposed_emi']:,.2f}/mo** → {o['revised_tenure_months']}m (saves ~₹{o['interest_difference']:,.2f}, DTI {o['resulting_dti_pct']}%)")
                if recs["decrease_options"]:
                    lines.append("\n**To Decrease EMI (Lower Monthly Burden):**")
                    for o in recs["decrease_options"]:
                        lines.append(f"• {o['label']}: **₹{o['proposed_emi']:,.2f}/mo** → {o['revised_tenure_months']}m (+₹{o['interest_difference']:,.2f} extra interest, DTI {o['resulting_dti_pct']}%)")
                lines.append("\nSelect any option below to preview and submit for Bank Manager approval.")
                deterministic_summary = "\n".join(lines)

    # --- 4. DOCUMENT_CHECK ---
    elif intent == "DOCUMENT_CHECK":
        docs = data.get("customer_documents") or []
        uploads = data.get("uploaded_documents") or []
        evals = data.get("policy_evaluations") or []
        missing = [e for e in evals if e.get("evaluation_result") == "MISSING_DOCUMENT"]
        if missing:
            first = missing[0]
            doc_code = first["rule_id"].replace("DOC_DT_", "DT_")
            doc_name = first["explanation"].split("'")[1] if "'" in first["explanation"] else doc_code
            ui_action = "DOCUMENT_UPLOAD"
            action_data = {
                "document_type": doc_code,
                "document_name": doc_name,
                "missing_documents": [{"document_type_id": m["rule_id"].replace("DOC_", ""), "document_name": m["explanation"]} for m in missing],
                "required": True,
                "accepted_formats": ["pdf", "jpg", "jpeg", "png"],
            }
            deterministic_summary = (
                f"You currently have **{len(docs)}** existing document(s) and **{len(uploads)}** newly uploaded document(s). "
                f"**Missing mandatory document(s):** {len(missing)}. Please upload **{doc_name}** below."
            )
        else:
            deterministic_summary = (
                f"All mandatory documents for your current loan/application are present ({len(docs)} existing, {len(uploads)} uploaded). "
                "Note: test identity documents (PAN/Aadhaar) carry status `TEST_ONLY_UNVERIFIED` — *identity verification unavailable - test document*."
            )

    # --- 5. TOP_UP_INFO ---
    elif intent == "TOP_UP_INFO":
        deterministic_summary = (
            "An active loan's original sanctioned principal cannot be increased directly while it is being repaid. "
            "However, you can apply for a **separate new loan** (Personal, Vehicle, or Home) with fresh eligibility checks "
            "and Bank Manager approval. Select a loan type below to begin:"
        )
        ui_action = "LOAN_TYPE_SELECTION"
        action_data = {
            "options": [
                {"value": "PERSONAL", "label": "Personal Loan", "description": "Fresh eligibility & approval"},
                {"value": "VEHICLE", "label": "Vehicle Loan", "description": "Secured auto financing"},
                {"value": "HOME", "label": "Home Loan", "description": "Secured housing loan"},
            ]
        }
        next_workflow = {"flow": "NEW_LOAN", "step": "LOAN_TYPE"}

    # --- Structured interactive & exact product-list replies return deterministically ---
    if intent == "AVAILABLE_LOANS" or ui_action in ("LOAN_TYPE_SELECTION", "AMOUNT_INPUT", "TENURE_INPUT", "ELIGIBILITY_RESULT", "DOCUMENT_UPLOAD", "LOAN_PROPOSAL", "EMI_MODIFICATION", "EMI_OPTIONS"):
        return {
            "agent": "Loan Servicing Agent (Agent 4)",
            "final_response": deterministic_summary,
            "ui_action": ui_action,
            "action_data": action_data,
            "calculations": calculations,
            "requires_manager_approval": requires_manager,
            "next_workflow": next_workflow,
        }

    # --- Free-text replies (EXISTING_LOANS, PAYMENT_HISTORY, FAILED_PAYMENT_EXPLANATION, POLICY_AND_ELIGIBILITY, PROFILE_QUERY) ---
    fact_lines = []
    prof = data.get("profile") or {}
    if prof:
        fact_lines.append(f"Customer: {prof.get('full_name')} ({customer_id}), {prof.get('city')}")
    emp = data.get("employment") or {}
    if emp:
        fact_lines.append(f"Employer: {emp.get('employer_name')}, Monthly Income: ₹{float(emp.get('monthly_income', 0)):,.0f}")
    ca0 = (data.get("credit_assessments") or [None])[0]
    if ca0:
        fact_lines.append(f"Credit Score (synthetic): {ca0.get('credit_score')}")
    for l in (data.get("loans") or []):
        fact_lines.append(
            f"Loan {l['loan_id']} ({l['loan_type']}, {l['loan_status']}): Principal ₹{float(l['principal_amount']):,.0f}, "
            f"Rate {l['interest_rate']}%, EMI ₹{float(l['emi_amount']):,.2f}, Balance ₹{float(l['outstanding_balance']):,.2f}"
        )
    for ov in (data.get("overdue_installments") or []):
        fact_lines.append(f"Overdue #{ov['installment_number']} due {ov['due_date']}: ₹{float(ov['total_due']):,.2f}")
    for fee in (data.get("late_fees") or [])[:4]:
        fact_lines.append(f"Late Fee {fee['transaction_date']}: ₹{float(fee['amount']):,.2f} ({fee['description']})")
    for ap in (data.get("loan_applications") or []):
        fact_lines.append(f"App {ap['application_id']} ({ap['loan_type']}): ₹{float(ap['requested_amount']):,.0f}, {ap['application_status']}")
    pays = data.get("payments") or []
    if pays:
        ok_c = sum(1 for p in pays if p["payment_status"] == "SUCCESS")
        fl_c = sum(1 for p in pays if p["payment_status"] == "FAILED")
        fact_lines.append(f"Recent Payments: {ok_c} success, {fl_c} failed")
        for fp in [p for p in pays if p["payment_status"] == "FAILED"][:3]:
            fact_lines.append(f"Failed Attempt {fp['payment_date']}: ₹{float(fp['payment_amount']):,.2f} ({fp['failure_reason']})")
    for p in (agent3_result.get("passages") or [])[:3]:
        fact_lines.append(f"Policy ({p['policy_id']} v{p['version']} p.{p['page_number']} {p['section']}): {p['text'][:360]}")
    for df in (agent3_result.get("document_verification_findings") or [])[:8]:
        fact_lines.append(f"Doc {df['document_name']}: {df['verification_status']} ({df['note']})")
    facts_str = "\n".join(fact_lines)

    user_prompt = (
        f"Customer Question: {user_message}\n\n"
        f"Verified Customer, Loan, Document & Policy Facts:\n{facts_str}\n\n"
        "Respond clearly and thoroughly in friendly plain English (NEVER output raw JSON). "
        "Cite exact ₹ amounts, dates, loan/application IDs, and policy IDs from the facts above. "
        "If any test identity document is listed as TEST_ONLY_UNVERIFIED, explicitly note: 'identity verification unavailable - test document'."
    )
    try:
        final_text = invoke_llm(SERVICING_SYSTEM_PROMPT, user_prompt, timeout_sec=45)
        if not final_text:
            final_text = deterministic_summary or _build_fallback_answer(data, agent3_result)
    except Exception:
        final_text = deterministic_summary or _build_fallback_answer(data, agent3_result)

    return {
        "agent": "Loan Servicing Agent (Agent 4)",
        "final_response": final_text,
        "ui_action": ui_action,
        "action_data": action_data,
        "calculations": calculations,
        "requires_manager_approval": requires_manager,
        "next_workflow": next_workflow,
    }


def _build_fallback_answer(data: dict[str, Any], agent3: dict[str, Any]) -> str:
    profile = data.get("profile") or {}
    emp = data.get("employment") or {}
    loans = data.get("loans") or []
    overdue = data.get("overdue_installments") or []
    lines = []
    if profile:
        lines.append(f"**Customer:** {profile.get('full_name')} (`{profile.get('customer_id')}`) — {profile.get('city')}")
    if emp:
        lines.append(f"**Income:** {emp.get('employer_name')} · ₹{float(emp.get('monthly_income', 0)):,.2f}/mo")
    if loans:
        l = loans[0]
        lines.append(f"**Active Loan `{l['loan_id']}` ({l['loan_type']}):** Principal ₹{float(l['principal_amount']):,.2f} · Rate {l['interest_rate']}% · EMI ₹{float(l['emi_amount']):,.2f} · Balance **₹{float(l['outstanding_balance']):,.2f}**")
    if overdue:
        lines.append(f"**Overdue Installments:** {len(overdue)} overdue")
    if agent3.get("policies_accessed"):
        lines.append(f"**Policy Sources:** {', '.join(agent3['policies_accessed'])}")
    return "\n\n".join(lines)
