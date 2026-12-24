"""LangGraph shared state schema for the 4-agent Loan Servicing system."""

from __future__ import annotations

from typing import Any, Callable, TypedDict


class AgentState(TypedDict, total=False):
    request_id: str
    conversation_id: str
    user_id: int
    username: str
    viewer_role: str
    customer_id: str
    customer_name: str
    user_message: str
    pending_workflow: dict[str, Any] | None
    next_workflow: dict[str, Any] | None
    clear_workflow: bool
    intent: str
    loan_type: str | None
    requested_amount: float | None
    requested_tenure: int | None
    proposed_emi: float | None
    execution_plan: list[str]
    agents_required: list[str]
    round_number: int
    max_rounds: int
    agent2_tasks: list[str]
    agent3_query: str | None
    agent2_result: dict[str, Any]
    agent3_result: dict[str, Any]
    needs_followup: bool
    followup_reason: str | None
    final_response: str
    ui_action: str
    action_data: dict[str, Any]
    requires_manager_approval: bool
    execution_events: list[dict[str, Any]]
    emit: Callable[[dict[str, Any]], None]
    started_at: float
