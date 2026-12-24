"""Deterministic Decimal-safe reducing-balance EMI & modification calculator."""

from __future__ import annotations

import math
from decimal import Decimal, ROUND_HALF_UP
from typing import Any


def q2(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def calculate_emi(principal: Decimal | float, annual_rate_pct: Decimal | float, tenure_months: int) -> Decimal:
    """Standard reducing-balance EMI = P * r * (1+r)^n / ((1+r)^n - 1)."""
    p = Decimal(str(principal))
    r = (Decimal(str(annual_rate_pct)) / Decimal("100")) / Decimal("12")
    n = int(tenure_months)
    if p <= 0 or n <= 0:
        raise ValueError("Principal and tenure must be positive.")
    if r == 0:
        return q2(p / Decimal(n))
    factor = (Decimal("1") + r) ** n
    emi = p * r * factor / (factor - Decimal("1"))
    return q2(emi)


def build_loan_proposal(principal: float, annual_rate_pct: float, tenure_months: int) -> dict[str, Any]:
    p = q2(principal)
    rate = q2(annual_rate_pct)
    emi = calculate_emi(p, rate, tenure_months)
    total_repayment = q2(emi * tenure_months)
    total_interest = q2(total_repayment - p)
    return {
        "principal": float(p),
        "annual_interest_rate_pct": float(rate),
        "tenure_months": int(tenure_months),
        "estimated_emi": float(emi),
        "total_interest": float(total_interest),
        "total_repayment": float(total_repayment),
        "is_estimate": True,
    }


def simulate_schedule_stats(outstanding_principal: float, annual_rate_pct: float, monthly_emi: float, max_months: int = 480) -> dict[str, Any]:
    """Simulate month-by-month repayment on actual outstanding principal."""
    bal = q2(outstanding_principal)
    r = (Decimal(str(annual_rate_pct)) / Decimal("100")) / Decimal("12")
    emi = q2(monthly_emi)
    min_interest = q2(bal * r)
    if emi <= min_interest:
        raise ValueError(f"Proposed EMI (₹{float(emi):,.2f}) must exceed monthly interest (₹{float(min_interest):,.2f}).")

    total_interest = Decimal("0.00")
    total_paid = Decimal("0.00")
    months = 0
    schedule_preview: list[dict[str, float | int]] = []

    while bal > Decimal("0.00") and months < max_months:
        months += 1
        interest_part = q2(bal * r)
        principal_part = emi - interest_part
        if principal_part >= bal:
            principal_part = bal
            payment = q2(principal_part + interest_part)
        else:
            payment = emi
        bal = q2(bal - principal_part)
        total_interest = q2(total_interest + interest_part)
        total_paid = q2(total_paid + payment)
        if months <= 6:
            schedule_preview.append(
                {
                    "month": months,
                    "principal": float(principal_part),
                    "interest": float(interest_part),
                    "payment": float(payment),
                    "remaining_balance": float(bal),
                }
            )

    return {
        "months": months,
        "total_interest": float(total_interest),
        "total_repayment": float(total_paid),
        "schedule_preview": schedule_preview,
    }


def calculate_emi_modification(
    outstanding_principal: float,
    annual_rate_pct: float,
    current_emi: float,
    remaining_tenure: int,
    proposed_emi: float,
) -> dict[str, Any]:
    """Compare current vs. proposed EMI on actual outstanding principal (interest rate unchanged)."""
    cur_stats = simulate_schedule_stats(outstanding_principal, annual_rate_pct, current_emi)
    new_stats = simulate_schedule_stats(outstanding_principal, annual_rate_pct, proposed_emi)
    interest_savings = q2(Decimal(str(cur_stats["total_interest"])) - Decimal(str(new_stats["total_interest"])))
    months_saved = max(0, remaining_tenure - new_stats["months"])
    return {
        "outstanding_principal": float(q2(outstanding_principal)),
        "annual_interest_rate_pct": float(q2(annual_rate_pct)),
        "current_emi": float(q2(current_emi)),
        "proposed_emi": float(q2(proposed_emi)),
        "current_remaining_tenure": int(remaining_tenure),
        "revised_tenure_months": int(new_stats["months"]),
        "months_saved": int(months_saved),
        "current_total_interest": cur_stats["total_interest"],
        "revised_total_interest": new_stats["total_interest"],
        "estimated_interest_savings": float(interest_savings),
        "current_total_repayment": cur_stats["total_repayment"],
        "revised_total_repayment": new_stats["total_repayment"],
        "revised_schedule_preview": new_stats["schedule_preview"],
        "is_estimate": True,
        "note": "Estimate only. Existing interest rate is unchanged; formal bank approval required.",
    }


def recommend_emi_options(
    outstanding_principal: float,
    annual_rate_pct: float,
    current_emi: float,
    remaining_tenure: int,
    monthly_income: float,
    other_emis: float,
    max_dti_pct: float,
) -> dict[str, Any]:
    """
    Deterministically compute safe INCREASE and DECREASE monthly EMI options
    grounded in actual outstanding principal, income, and policy max DTI.
    """
    max_total_emi = (monthly_income * (max_dti_pct / 100.0)) if monthly_income > 0 else current_emi * 1.5
    max_safe_emi = max(current_emi, round(max_total_emi - other_emis, 2))
    monthly_interest = round(outstanding_principal * ((annual_rate_pct / 100.0) / 12.0), 2)
    min_viable_emi = round(monthly_interest * 1.25, 2)

    increase_options: list[dict[str, Any]] = []
    for label, pct in [("Moderate (+10%)", 1.10), ("Accelerated (+20%)", 1.20), ("Aggressive (+35%)", 1.35)]:
        cand = round(current_emi * pct, 2)
        if cand <= max_safe_emi:
            calc = calculate_emi_modification(outstanding_principal, annual_rate_pct, current_emi, remaining_tenure, cand)
            dti = round(((other_emis + cand) / monthly_income) * 100.0, 2) if monthly_income > 0 else None
            increase_options.append(
                {
                    "label": label,
                    "direction": "INCREASE",
                    "proposed_emi": cand,
                    "revised_tenure_months": calc["revised_tenure_months"],
                    "months_saved": calc["months_saved"],
                    "interest_difference": calc["estimated_interest_savings"],
                    "resulting_dti_pct": dti,
                }
            )
    # Always include the max safe ceiling if it adds a meaningfully higher option
    if not increase_options and max_safe_emi > current_emi + 200:
        cand = round(max_safe_emi, 2)
        calc = calculate_emi_modification(outstanding_principal, annual_rate_pct, current_emi, remaining_tenure, cand)
        dti = round(((other_emis + cand) / monthly_income) * 100.0, 2) if monthly_income > 0 else None
        increase_options.append(
            {
                "label": "Max Safe Cap",
                "direction": "INCREASE",
                "proposed_emi": cand,
                "revised_tenure_months": calc["revised_tenure_months"],
                "months_saved": calc["months_saved"],
                "interest_difference": calc["estimated_interest_savings"],
                "resulting_dti_pct": dti,
            }
        )

    decrease_options: list[dict[str, Any]] = []
    for label, pct in [("Light Relief (-10%)", 0.90), ("Extended Relief (-20%)", 0.80)]:
        cand = round(current_emi * pct, 2)
        if cand > min_viable_emi:
            try:
                calc = calculate_emi_modification(outstanding_principal, annual_rate_pct, current_emi, remaining_tenure, cand)
                dti = round(((other_emis + cand) / monthly_income) * 100.0, 2) if monthly_income > 0 else None
                decrease_options.append(
                    {
                        "label": label,
                        "direction": "DECREASE",
                        "proposed_emi": cand,
                        "revised_tenure_months": calc["revised_tenure_months"],
                        "months_saved": calc["revised_tenure_months"] - remaining_tenure,
                        "interest_difference": round(calc["revised_total_interest"] - calc["current_total_interest"], 2),
                        "resulting_dti_pct": dti,
                    }
                )
            except ValueError:
                pass

    return {
        "outstanding_principal": float(q2(outstanding_principal)),
        "annual_interest_rate_pct": float(q2(annual_rate_pct)),
        "current_emi": float(q2(current_emi)),
        "remaining_tenure": int(remaining_tenure),
        "monthly_income": float(q2(monthly_income)),
        "max_dti_pct": float(max_dti_pct),
        "max_safe_emi": float(q2(max_safe_emi)),
        "increase_options": increase_options,
        "decrease_options": decrease_options,
        "note": "Estimates only; existing interest rate stays unchanged and Bank Manager approval is required.",
    }
