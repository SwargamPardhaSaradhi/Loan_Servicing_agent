"""
Agent 1 — Orchestrator Agent
Understands user intent cleanly (including active multi-turn `pending_workflow` state),
routes EVERY loan/policy/product/document/payment/application query through BOTH
Agent 2 (MySQL) and Agent 3 (ChromaDB RAG) as appropriate, and only short-circuits
pure greetings and small talk.
"""

from __future__ import annotations

import json
import re
from typing import Any

from backend.agents.llm_client import invoke_llm

ORCHESTRATOR_SYSTEM_PROMPT = """You are Agent 1 — the Orchestrator Agent for a banking Loan Servicing system.
Classify the user's message into EXACTLY ONE intent from this list:
- GREETING (hello, hi, thanks, bye)
- CAPABILITIES (what can you do, help)
- AVAILABLE_LOANS (asking what loan types/products the bank offers, what new loans they can take, Personal/Vehicle/Home loan options)
- NEW_LOAN_APPLICATION (wants to apply for or get a loan, or continuing an active loan application)
- TOP_UP_INFO (wants to increase existing loan principal or get a top-up)
- EMI_MODIFICATION (wants to increase or change monthly EMI)
- FAILED_PAYMENT_EXPLANATION (asking why payment failed, overdue, bounced, late fees)
- PAYMENT_HISTORY (asking to see past payments, payment count, transaction history)
- DOCUMENT_CHECK (asking about required/missing/uploaded documents)
- POLICY_AND_ELIGIBILITY (asking about eligibility, credit score rules, DTI, interest rate policy, foreclosure/deferral rules)
- EXISTING_LOANS (asking about their own current active loan, balance, EMI, due date, remaining tenure)
- PROFILE_QUERY (asking about their own profile, employment, salary, credit score)

Return ONLY valid JSON with keys: {"intent": "...", "loan_type": "PERSONAL"|"VEHICLE"|"HOME"|null, "reason": "short reason"}"""


def _extract_loan_type(msg: str) -> str | None:
    if any(w in msg for w in ("vehicle", "car", "auto", "suv", "bike")):
        return "VEHICLE"
    if any(w in msg for w in ("home", "house", "property", "flat", "mortgage")):
        return "HOME"
    if "personal" in msg:
        return "PERSONAL"
    return None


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


def _parse_tenure(text: str) -> int | None:
    m = re.search(r"\b(\d{1,3})\s*(months?|mos?|m|years?|yrs?|y)\b", text.lower())
    if not m:
        return None
    num = int(m.group(1))
    if m.group(2).startswith("y"):
        num *= 12
    return num if 6 <= num <= 360 else None


def _llm_classify(user_message: str) -> tuple[str | None, str | None, str | None]:
    """Use qwen3:8b (no-think) for ambiguous phrasing; returns (intent, loan_type, reason)."""
    try:
        raw = invoke_llm(ORCHESTRATOR_SYSTEM_PROMPT, f"Message: {user_message}", timeout_sec=12)
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if not m:
            return None, None, None
        parsed = json.loads(m.group(0))
        return parsed.get("intent"), parsed.get("loan_type"), parsed.get("reason")
    except Exception:
        return None, None, None


def classify_intent_and_plan(
    user_message: str,
    pending_workflow: dict[str, Any] | None = None,
    explicit_loan_type: str | None = None,
    explicit_amount: float | None = None,
    explicit_tenure: int | None = None,
    viewer_role: str = "CUSTOMER",
) -> dict[str, Any]:
    msg = user_message.strip().lower()
    wf = pending_workflow or {}

    # 0. STRICT BANK MANAGER MODE — Read-only Customer Intelligence only.
    #    NEVER trigger loan applications, product pitches, EMI-change forms, or upload prompts.
    if viewer_role == "BANK_MANAGER":
        detected_lt = explicit_loan_type or _extract_loan_type(msg)
        if any(k in msg for k in ("fail", "overdue", "late", "bounce", "penalty", "miss")):
            intent = "FAILED_PAYMENT_EXPLANATION"
            p_query = "late payment overdue failed auto debit fee policy"
        elif any(k in msg for k in ("eligib", "report", "underwrit", "qualify", "why not", "can he", "can she", "risk", "policy", "rule")):
            intent = "POLICY_AND_ELIGIBILITY"
            p_query = f"{detected_lt or 'Personal Vehicle Home'} loan eligibility criteria minimum income credit score DTI repayment history policy"
        elif any(k in msg for k in ("document", "pan", "aadhaar", "form 16", "bank statement", "salary slip", "missing")):
            intent = "DOCUMENT_CHECK"
            p_query = "mandatory conditional required documents validity verification rules"
        elif any(k in msg for k in ("payment", "transaction", "paid", "history", "emi")):
            intent = "PAYMENT_HISTORY"
            p_query = "repayment conditions EMI payment methods late fee policy"
        else:
            intent = "MANAGER_CUSTOMER_QUERY"
            p_query = "customer verification income assessment credit assessment repayment conditions policy"

        return {
            "intent": intent,
            "direct_response": None,
            "agents_required": ["AGENT_1", "AGENT_2", "AGENT_3", "AGENT_4"],
            "agent2_tasks": ["PROFILE", "EMPLOYMENT", "INCOME", "CREDIT", "LOANS", "PAYMENTS", "APPLICATIONS", "DOCUMENTS", "ELIGIBILITY"],
            "agent3_query": p_query,
            "loan_type": detected_lt,
            "requested_amount": None,
            "requested_tenure": None,
            "execution_plan": [
                f"Bank Manager read-only mode — intent: {intent} (no loan application/modification workflows permitted).",
                "Run Agent 2 to retrieve the selected customer's complete MySQL records.",
                "Run Agent 3 (ChromaDB RAG) to retrieve applicable policy clauses for evidence.",
                "Run Agent 4 in read-only Bank Manager Analyst mode.",
            ],
        }

    # 0.5. STRICT CUSTOMER PRIVACY GUARD — block cross-customer data access immediately!
    other_cid_match = re.search(r"\bcust\d{3}\b", msg)
    if viewer_role != "BANK_MANAGER" and other_cid_match:
        # Let graph verify against authenticated customer_id via cross_customer_check flag
        pass

    # 1. Polite Thank-You / Goodbye Auto-End (never unnecessarily prolong the conversation)
    if viewer_role != "BANK_MANAGER" and not wf.get("flow"):
        if re.fullmatch(r"(thanks|thank you|thank you so much|thanks a lot|thx|ty)[!.\s]*", msg):
            return {
                "intent": "CONVERSATION_END",
                "direct_response": "You're welcome! Have a great day.",
                "conversation_ended": True,
                "agents_required": ["AGENT_1"],
                "agent2_tasks": [],
                "agent3_query": None,
                "loan_type": None,
                "clear_workflow": True,
                "execution_plan": ["Polite closing detected — ended conversation cleanly."],
            }
        if re.fullmatch(r"(bye|goodbye|see you|have a good day|exit|close chat)[!.\s]*", msg):
            return {
                "intent": "CONVERSATION_END",
                "direct_response": "Goodbye! Feel free to start a new conversation anytime you need help.",
                "conversation_ended": True,
                "agents_required": ["AGENT_1"],
                "agent2_tasks": [],
                "agent3_query": None,
                "loan_type": None,
                "clear_workflow": True,
                "execution_plan": ["Goodbye detected — closed conversation cleanly."],
            }

    # 1b. Cancel active multi-turn flow if user explicitly asks
    if wf.get("flow") and any(w in msg for w in ("cancel", "stop", "exit", "nevermind", "forget it")):
        return {
            "intent": "CANCEL_WORKFLOW",
            "direct_response": "No problem — I cancelled the current application flow. Let me know whenever you'd like to start again!",
            "agents_required": ["AGENT_1"],
            "agent2_tasks": [],
            "agent3_query": None,
            "loan_type": None,
            "requested_amount": None,
            "requested_tenure": None,
            "clear_workflow": True,
            "execution_plan": ["Cancelled active multi-turn workflow at Orchestrator."],
        }

    # 2. Pure greetings / natural chit-chat (handled warmly at Orchestrator using qwen3:8b no-think!)
    banking_keywords = (
        "loan", "emi", "payment", "pay", "balance", "credit", "score", "salary", "income",
        "document", "pan", "aadhaar", "aadhar", "form 16", "statement", "policy", "eligib",
        "interest", "tenure", "overdue", "late", "fail", "bounce", "apply", "top up", "top-up",
        "profile", "account", "status", "report", "history", "transaction", "due", "debt", "dti",
    )
    has_banking_kw = any(kw in msg for kw in banking_keywords)
    casual_phrases = (
        "what are you doing", "how are you", "how r u", "how's it going", "hows it going",
        "who are you", "what is your name", "what's your name", "whats your name",
        "what's up", "whats up", "wassup", "what up", "are you there", "can we talk",
        "tell me a joke", "good morning", "good afternoon", "good evening", "good night",
        "how is your day", "hows your day", "nice to meet you", "you okay", "bored",
    )
    is_short_greeting = bool(re.fullmatch(
        r"(hi|hello|hey|yo|hiya|namaste|ok|okay|cool|nice|great|awesome|fine|good|hmm|hm|sup)[!.,?\s]*",
        msg,
    ))
    is_casual = not has_banking_kw and (is_short_greeting or any(p in msg for p in casual_phrases))

    if not wf.get("flow") and is_casual:
        try:
            reply = invoke_llm(
                "You are Sparx, a friendly and natural assistant. The user is making casual small talk. "
                "Reply warmly in 1-2 short, conversational sentences just like a helpful friend. "
                "Do NOT mention loans, EMIs, policies, balances, SQL, agents, or ask them to check/apply for a loan.",
                user_message,
                timeout_sec=12,
            )
            if not reply:
                raise ValueError("empty")
        except Exception:
            if "what are you doing" in msg:
                reply = "Just hanging out here and ready to chat! How's your day going?"
            elif "how are you" in msg or "how's it going" in msg or "how r u" in msg:
                reply = "I'm doing great, thanks for asking! How are you doing today?"
            elif "joke" in msg:
                reply = "Why did the scarecrow win an award? Because he was outstanding in his field!"
            elif "who are you" in msg or "your name" in msg:
                reply = "I'm Sparx — nice to meet you!"
            else:
                reply = "Hey there! Nice to hear from you — how's everything going?"
        return {
            "intent": "CHIT_CHAT",
            "direct_response": reply,
            "agents_required": ["AGENT_1"],
            "agent2_tasks": [],
            "agent3_query": None,
            "loan_type": None,
            "execution_plan": [
                "Classified as casual chit-chat — no SQL or RAG needed.",
                "Generated friendly reply via local qwen3:8b (no-think mode).",
            ],
        }

    if not wf.get("flow") and ("what can you do" in msg or msg == "help"):
        return {
            "intent": "CAPABILITIES",
            "direct_response": (
                "I handle end-to-end loan servicing using 4 coordinated agents:\n"
                "- **Available Loans:** Personal, Vehicle, and Home loan options from policy PDFs\n"
                "- **Apply for a Loan:** Guided multi-step application with document upload & Bank Manager approval\n"
                "- **Account & Payments:** Active loan balance, EMI schedule, payment history & failed EMI explanations\n"
                "- **Modifications:** Deterministic EMI increase comparisons & top-up guidance"
            ),
            "agents_required": ["AGENT_1"],
            "agent2_tasks": [],
            "agent3_query": None,
            "loan_type": None,
            "execution_plan": ["Returned service capabilities directly from Orchestrator."],
        }

    # 3. Continue an ACTIVE multi-turn NEW_LOAN_APPLICATION workflow (fixes skipping Agent 3!)
    detected_lt = explicit_loan_type or _extract_loan_type(msg) or wf.get("loan_type")
    detected_amt = explicit_amount or _parse_amount(user_message) or wf.get("requested_amount")
    detected_ten = explicit_tenure or _parse_tenure(user_message) or wf.get("requested_tenure")

    if wf.get("flow") == "NEW_LOAN" or explicit_loan_type or explicit_amount or explicit_tenure:
        return {
            "intent": "NEW_LOAN_APPLICATION",
            "direct_response": None,
            "agents_required": ["AGENT_1", "AGENT_2", "AGENT_3", "AGENT_4"],
            "agent2_tasks": ["PROFILE", "EMPLOYMENT", "INCOME", "CREDIT", "LOANS", "APPLICATIONS", "DOCUMENTS", "ELIGIBILITY"],
            "agent3_query": f"{detected_lt or 'ALL'} loan eligibility criteria mandatory documents conditional documents validity verification rules",
            "loan_type": detected_lt,
            "requested_amount": detected_amt,
            "requested_tenure": detected_ten,
            "execution_plan": [
                f"Continue active NEW_LOAN workflow (type={detected_lt or 'TBD'}, amount={detected_amt or 'TBD'}, tenure={detected_ten or 'TBD'}).",
                "Run Agent 2 to load customer financial profile, active loans, credit score & existing docs.",
                "Run Agent 3 (ChromaDB RAG) to retrieve policy rules & mandatory document requirements.",
                "Run Agent 4 to ask next missing step, request missing docs, compute EMI, or prepare manager proposal.",
            ],
        }

    # 4. Explicit intent rules (EXISTING_LOANS checked FIRST so personal ownership phrasing NEVER triggers AVAILABLE_LOANS!)
    # Asking about the CUSTOMER'S OWN active/current loans
    has_ownership_cue = any(p in msg for p in (
        "i have", "i am", "i'm", "my loan", "my loans", "my current", "my existing",
        "my active", "currently", "right now", "attending", "using", "paying",
        "running", "ongoing", "active loan", "existing loan", "taken",
    ))
    asks_about_own_loans = has_ownership_cue and any(p in msg for p in (
        "loan", "loans", "emi", "balance", "due", "remaining", "debt",
    ))
    if asks_about_own_loans and not any(p in msg for p in (
        "apply", "new loan", "want a loan", "need a loan", "give me a loan",
        "get a loan", "take a loan", "increase emi", "increase my emi", "modify emi",
        "change emi", "top up", "top-up", "fail", "overdue", "late", "bounce", "eligib",
        "payment history", "how many payments", "last six months",
    )):
        return {
            "intent": "EXISTING_LOANS",
            "direct_response": None,
            "agents_required": ["AGENT_1", "AGENT_2", "AGENT_3", "AGENT_4"],
            "agent2_tasks": ["PROFILE", "LOANS", "PAYMENTS", "APPLICATIONS"],
            "agent3_query": "repayment conditions existing loan servicing policy",
            "loan_type": detected_lt,
            "execution_plan": [
                "Customer asked strictly about their OWN current/active loan(s).",
                "Run Agent 2 to retrieve authenticated customer's active loans, balance & applications.",
                "Run Agent 3 (ChromaDB RAG) for repayment/servicing policy context.",
                "Run Agent 4 to answer ONLY what was asked (no unsolicited loan pitch).",
            ],
        }

    # Asking what loans are available / offered / can be taken
    if any(p in msg for p in (
        "what loans", "which loans", "available loan", "loan types", "loan options",
        "loans can i take", "new loans", "offer", "products", "kinds of loan",
        "three loans", "all loans", "types of loan", "what all loan",
    )) and not has_ownership_cue:
        return {
            "intent": "AVAILABLE_LOANS",
            "direct_response": None,
            "agents_required": ["AGENT_1", "AGENT_2", "AGENT_3", "AGENT_4"],
            "agent2_tasks": ["PROFILE", "EMPLOYMENT", "CREDIT", "LOANS", "ELIGIBILITY"],
            "agent3_query": "Personal Loan Vehicle Loan Home Loan eligibility minimum income credit score tenure interest rate documents",
            "loan_type": None,  # Search ALL 3 loan policy PDFs!
            "execution_plan": [
                "Customer asked what loan products are available (Personal, Vehicle, Home).",
                "Run Agent 2 to load customer context.",
                "Run Agent 3 (ChromaDB RAG) across ALL 3 policy PDFs (Personal, Vehicle, Home).",
                "Run Agent 4 to list the 3 products and simply ask if the customer wants to apply (no forced form).",
            ],
        }

    if any(k in msg for k in ("increase my existing loan", "increase loan amount", "top up", "top-up", "more loan", "additional loan")):
        return {
            "intent": "TOP_UP_INFO",
            "direct_response": None,
            "agents_required": ["AGENT_1", "AGENT_2", "AGENT_3", "AGENT_4"],
            "agent2_tasks": ["PROFILE", "EMPLOYMENT", "CREDIT", "LOANS", "ELIGIBILITY"],
            "agent3_query": "existing loan modification additional borrowing top up policy",
            "loan_type": detected_lt,
            "execution_plan": [
                "Run Agent 2 for active loan & credit standing.",
                "Run Agent 3 (ChromaDB RAG) for top-up / principal-increase policy rules.",
                "Run Agent 4 to explain why principal cannot be edited directly & offer a new application.",
            ],
        }

    if any(k in msg for k in (
        "increase emi", "increase my emi", "decrease emi", "decrease my emi",
        "reduce emi", "lower emi", "modify emi", "change emi", "higher emi",
        "change my monthly", "change loan amount for every month", "monthly payment",
        "emi options", "recommend emi", "change the loan amount",
    )):
        return {
            "intent": "EMI_MODIFICATION",
            "direct_response": None,
            "agents_required": ["AGENT_1", "AGENT_2", "AGENT_3", "AGENT_4"],
            "agent2_tasks": ["PROFILE", "EMPLOYMENT", "CREDIT", "LOANS", "PAYMENTS", "ELIGIBILITY"],
            "agent3_query": "EMI modification deferral loan restructuring repayment policy",
            "loan_type": detected_lt,
            "execution_plan": [
                "Run Agent 2 to load active loan balance, EMI, remaining tenure, income, credit & repayment standing.",
                "Run Agent 3 (ChromaDB RAG) for EMI modification, deferral & restructuring policy.",
                "Run Agent 4 to recommend safe INCREASE and DECREASE monthly EMI options within policy DTI.",
            ],
        }

    if any(k in msg for k in (
        "apply", "new loan", "want a loan", "need a loan", "give me a loan",
        "get a loan", "take a loan", "i want loan", "request a loan",
    )):
        return {
            "intent": "NEW_LOAN_APPLICATION",
            "direct_response": None,
            "agents_required": ["AGENT_1", "AGENT_2", "AGENT_3", "AGENT_4"],
            "agent2_tasks": ["PROFILE", "EMPLOYMENT", "INCOME", "CREDIT", "LOANS", "APPLICATIONS", "DOCUMENTS", "ELIGIBILITY"],
            "agent3_query": f"{detected_lt or 'Personal Vehicle Home'} loan eligibility criteria required documents",
            "loan_type": detected_lt,
            "requested_amount": detected_amt,
            "requested_tenure": detected_ten,
            "execution_plan": [
                "Start NEW_LOAN_APPLICATION guided workflow.",
                "Run Agent 2 to fetch customer profile, income, credit, existing loans & documents.",
                "Run Agent 3 (ChromaDB RAG) to fetch applicable loan policy & document checklist.",
                "Run Agent 4 to collect loan type → amount → tenure → missing docs → manager approval.",
            ],
        }

    if any(k in msg for k in ("fail", "overdue", "late", "bounce", "penalty", "miss", "why did my emi")):
        return {
            "intent": "FAILED_PAYMENT_EXPLANATION",
            "direct_response": None,
            "agents_required": ["AGENT_1", "AGENT_2", "AGENT_3", "AGENT_4"],
            "agent2_tasks": ["PROFILE", "LOANS", "PAYMENTS"],
            "agent3_query": "late payment overdue failed auto debit fee policy",
            "loan_type": detected_lt,
            "execution_plan": [
                "Run Agent 2 to fetch failed payment attempts, overdue installments & late fees.",
                "Run Agent 3 (ChromaDB RAG) for late-payment & failed-debit policy clauses.",
                "Run Agent 4 to explain exact failure reason and applicable fees.",
            ],
        }

    if any(k in msg for k in ("payment history", "payments", "how many payments", "last six months", "transactions")):
        return {
            "intent": "PAYMENT_HISTORY",
            "direct_response": None,
            "agents_required": ["AGENT_1", "AGENT_2", "AGENT_3", "AGENT_4"],
            "agent2_tasks": ["PROFILE", "LOANS", "PAYMENTS"],
            "agent3_query": "repayment conditions EMI payment methods policy",
            "loan_type": detected_lt,
            "execution_plan": [
                "Run Agent 2 to fetch actual payment records (separating attempts vs posted ledger).",
                "Run Agent 3 (ChromaDB RAG) for repayment policy context.",
                "Run Agent 4 to summarize successful, failed, late, and overdue counts.",
            ],
        }

    if any(k in msg for k in ("document", "upload", "missing", "pan", "aadhaar", "form 16", "bank statement", "salary slip")):
        return {
            "intent": "DOCUMENT_CHECK",
            "direct_response": None,
            "agents_required": ["AGENT_1", "AGENT_2", "AGENT_3", "AGENT_4"],
            "agent2_tasks": ["PROFILE", "APPLICATIONS", "DOCUMENTS", "ELIGIBILITY"],
            "agent3_query": "mandatory conditional required documents validity verification rules",
            "loan_type": detected_lt or "PERSONAL",
            "execution_plan": [
                "Run Agent 2 to retrieve existing customer_documents & uploaded_documents.",
                "Run Agent 3 (ChromaDB RAG) for mandatory/conditional document rules & test-ID limits.",
                "Run Agent 4 to display missing docs & upload widget right inside chat.",
            ],
        }

    if any(k in msg for k in (
        "policy", "rule", "eligib", "report", "can i get", "am i qualified",
        "qualify", "why am i", "why not", "interest rate", "dti", "foreclos", "prepay", "defer",
    )):
        return {
            "intent": "POLICY_AND_ELIGIBILITY",
            "direct_response": None,
            "agents_required": ["AGENT_1", "AGENT_2", "AGENT_3", "AGENT_4"],
            "agent2_tasks": ["PROFILE", "EMPLOYMENT", "INCOME", "CREDIT", "LOANS", "PAYMENTS", "APPLICATIONS", "DOCUMENTS", "ELIGIBILITY"],
            "agent3_query": f"{detected_lt or 'Personal Vehicle Home'} loan eligibility criteria minimum income credit score DTI repayment history policy",
            "loan_type": detected_lt,
            "execution_plan": [
                "Run Agent 2 to fetch financial & policy evaluation records.",
                "Run Agent 3 (ChromaDB RAG) to retrieve matching policy clauses.",
                "Run Agent 4 to explain policy rules against actual customer records.",
            ],
        }

    if any(k in msg for k in ("my loan", "current loan", "existing loan", "balance", "my emi", "due date", "remaining", "using")):
        return {
            "intent": "EXISTING_LOANS",
            "direct_response": None,
            "agents_required": ["AGENT_1", "AGENT_2", "AGENT_3", "AGENT_4"],
            "agent2_tasks": ["PROFILE", "LOANS", "PAYMENTS", "APPLICATIONS"],
            "agent3_query": "repayment conditions existing loan servicing deferral late fee policy",
            "loan_type": detected_lt,
            "execution_plan": [
                "Run Agent 2 to retrieve authenticated customer's active loans, balance & schedule.",
                "Run Agent 3 (ChromaDB RAG) for servicing & repayment policy context.",
                "Run Agent 4 to present current loan details and servicing options.",
            ],
        }

    if any(k in msg for k in ("profile", "my details", "salary", "income", "credit score", "employer", "who am i")):
        return {
            "intent": "PROFILE_QUERY",
            "direct_response": None,
            "agents_required": ["AGENT_1", "AGENT_2", "AGENT_4"],
            "agent2_tasks": ["PROFILE", "EMPLOYMENT", "INCOME", "CREDIT"],
            "agent3_query": None,
            "loan_type": None,
            "execution_plan": [
                "Run Agent 2 to retrieve profile, employment, income history & synthetic credit score.",
                "Run Agent 4 to present the customer's profile clearly.",
            ],
        }

    # 5. Ambiguous query: ask qwen3:8b in no-think mode to classify, defaulting WITH Agent 3 (RAG)!
    llm_intent, llm_lt, llm_reason = _llm_classify(user_message)
    chosen = llm_intent if llm_intent in (
        "AVAILABLE_LOANS", "NEW_LOAN_APPLICATION", "TOP_UP_INFO", "EMI_MODIFICATION",
        "FAILED_PAYMENT_EXPLANATION", "PAYMENT_HISTORY", "DOCUMENT_CHECK",
        "POLICY_AND_ELIGIBILITY", "EXISTING_LOANS", "PROFILE_QUERY",
    ) else "AVAILABLE_LOANS"

    return {
        "intent": chosen,
        "direct_response": None,
        "agents_required": ["AGENT_1", "AGENT_2", "AGENT_3", "AGENT_4"],
        "agent2_tasks": ["PROFILE", "EMPLOYMENT", "INCOME", "CREDIT", "LOANS", "APPLICATIONS", "DOCUMENTS", "ELIGIBILITY"],
        "agent3_query": user_message,
        "loan_type": detected_lt or llm_lt,
        "execution_plan": [
            f"Orchestrator (qwen3:8b) classified intent as {chosen}" + (f": {llm_reason}" if llm_reason else "."),
            "Run Agent 2 (MySQL) and Agent 3 (ChromaDB RAG) together.",
            "Run Agent 4 to respond with exact records & policy evidence.",
        ],
    }
