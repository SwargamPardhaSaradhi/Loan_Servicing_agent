"""
LangGraph Multi-Agent Orchestration Graph
Connects Agent 1 (Orchestrator), Agent 2 (Customer & Loan), Agent 3 (Payment & Policy),
and Agent 4 (Loan Servicing), emitting real-time SSE execution events at every step.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime
from typing import Any, Callable

from langgraph.graph import END, StateGraph
from sqlalchemy.orm import Session

from backend.agents.customer_loan_agent import run_customer_loan_agent
from backend.agents.loan_servicing_agent import run_loan_servicing_agent
from backend.agents.orchestrator_agent import classify_intent_and_plan
from backend.agents.payment_policy_agent import run_payment_policy_agent
from backend.orchestration.state import AgentState


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def _emit_event(state: AgentState, event_type: str, status: str, title: str, agent: str, payload: dict[str, Any]) -> None:
    evt = {
        "event_id": f"EVT-{uuid.uuid4().hex[:8].upper()}",
        "request_id": state["request_id"],
        "timestamp": _now_iso(),
        "event_type": event_type,
        "agent": agent,
        "title": title,
        "status": status,
        "payload": payload,
    }
    state.setdefault("execution_events", []).append(evt)
    emitter = state.get("emit")
    if emitter:
        emitter(evt)


def build_loan_servicing_graph(db: Session):
    """Build compiled LangGraph StateGraph bound to the request's SQLAlchemy session."""

    def orchestrator_node(state: AgentState) -> AgentState:
        _emit_event(
            state,
            "CUSTOMER_QUERY",
            "COMPLETED",
            "Customer Query Received",
            "Customer",
            {
                "query": state["user_message"],
                "customer_id": state["customer_id"],
                "request_id": state["request_id"],
            },
        )
        # STRICT BACKEND PRIVACY GUARD: if a CUSTOMER asks for another customer's ID or name, refuse immediately!
        if state.get("viewer_role", "CUSTOMER") != "BANK_MANAGER":
            import re as _re
            low_q = state["user_message"].lower()
            auth_cid = (state.get("customer_id") or "").upper()
            auth_name = (state.get("customer_name") or "").lower()
            mentioned_cids = {m.upper() for m in _re.findall(r"\bcust\d{3}\b", low_q)}
            other_cids = {c for c in mentioned_cids if c != auth_cid}
            known_names = {"aarav", "meera", "rohan", "sana"}
            other_names = {n for n in known_names if n in low_q and n not in auth_name}
            if other_cids or other_names:
                refusal = (
                    "I'm sorry, but accessing another customer's information is prohibited. "
                    "I can only assist you with your own account details."
                )
                state["intent"] = "PRIVACY_DENIED"
                state["agents_required"] = ["AGENT_1"]
                state["final_response"] = refusal
                state["ui_action"] = "TEXT"
                state["action_data"] = {"privacy_blocked": True}
                state["requires_manager_approval"] = False
                _emit_event(state, "ORCHESTRATOR", "COMPLETED", "Agent 1 — Privacy Guard", "Agent 1", {
                    "identified_intent": "PRIVACY_DENIED",
                    "agents_selected": ["AGENT_1"],
                    "execution_plan": ["Blocked cross-customer request at Orchestrator privacy guard."],
                })
                return state

        plan = classify_intent_and_plan(
            state["user_message"],
            pending_workflow=state.get("pending_workflow"),
            explicit_loan_type=state.get("loan_type"),
            explicit_amount=state.get("requested_amount"),
            explicit_tenure=state.get("requested_tenure"),
            viewer_role=state.get("viewer_role", "CUSTOMER"),
        )
        state["intent"] = plan["intent"]
        state["agents_required"] = plan["agents_required"]
        state["agent2_tasks"] = plan["agent2_tasks"]
        state["agent3_query"] = plan["agent3_query"]
        state["loan_type"] = plan.get("loan_type")
        if plan.get("requested_amount") is not None:
            state["requested_amount"] = plan["requested_amount"]
        if plan.get("requested_tenure") is not None:
            state["requested_tenure"] = plan["requested_tenure"]
        if plan.get("clear_workflow"):
            state["clear_workflow"] = True
            state["next_workflow"] = None
        state["execution_plan"] = plan["execution_plan"]

        _emit_event(
            state,
            "ORCHESTRATOR",
            "COMPLETED",
            "Agent 1 — Orchestrator Agent",
            "Agent 1",
            {
                "received_query": state["user_message"],
                "identified_intent": plan["intent"],
                "customer_id": state["customer_id"],
                "agents_selected": plan["agents_required"],
                "execution_plan": plan["execution_plan"],
                "tasks_for_agent_2": plan["agent2_tasks"],
                "policy_query_for_agent_3": plan["agent3_query"],
            },
        )

        if plan.get("direct_response"):
            state["final_response"] = plan["direct_response"]
            state["ui_action"] = "CONVERSATION_ENDED" if plan.get("conversation_ended") else "TEXT"
            state["action_data"] = {"conversation_ended": bool(plan.get("conversation_ended"))}
            state["requires_manager_approval"] = False
        return state

    def agent2_node(state: AgentState) -> AgentState:
        task_id = f"TSK-A2-{uuid.uuid4().hex[:6].upper()}"
        _emit_event(
            state,
            "AGENT_2",
            "IN_PROGRESS",
            "Agent 2 — Customer & Loan Agent",
            "Agent 2",
            {
                "task_id": task_id,
                "current_activity": f"Executing parameterized read-only MySQL queries for {', '.join(state.get('agent2_tasks', []))}",
                "requested_tasks": state.get("agent2_tasks", []),
            },
        )
        res = run_customer_loan_agent(
            db=db,
            customer_id=state["customer_id"],
            tasks=state.get("agent2_tasks", ["PROFILE"]),
            loan_type=state.get("loan_type"),
        )
        state["agent2_result"] = res
        data_snapshot = {
            "profile": (res["data"].get("profile") or {}).get("full_name"),
            "loan_count": len(res["data"].get("loans") or []),
            "overdue_count": len(res["data"].get("overdue_installments") or []),
            "payment_count": len(res["data"].get("payments") or []),
            "document_count": len(res["data"].get("customer_documents") or []),
        }
        _emit_event(
            state,
            "AGENT_2",
            "COMPLETED",
            "Agent 2 — Customer & Loan Agent",
            "Agent 2",
            {
                "task_id": task_id,
                "current_activity": f"Completed {len(res['queries_executed'])} SQL queries in {res['duration_ms']} ms",
                "tables_accessed": res["tables_accessed"],
                "queries_executed": res["queries_executed"],
                "duration_ms": res["duration_ms"],
                "data_keys": list(res["data"].keys()),
                "retrieved_summary": data_snapshot,
            },
        )
        _emit_event(
            state,
            "DATA_TRANSFER",
            "COMPLETED",
            "Agent 2 → Agent 1 → Agent 4",
            "Orchestrator Bus",
            {
                "from_agent": "Agent 2 (Customer & Loan)",
                "to_agent": "Agent 1 → Agent 4",
                "task_id": task_id,
                "transferred_keys": list(res["data"].keys()),
                "final_data_sent": data_snapshot,
                "duration_ms": res["duration_ms"],
            },
        )
        return state

    def agent3_node(state: AgentState) -> AgentState:
        task_id = f"TSK-A3-{uuid.uuid4().hex[:6].upper()}"
        query = state.get("agent3_query") or state["user_message"]
        _emit_event(
            state,
            "AGENT_3",
            "IN_PROGRESS",
            "Agent 3 — Payment & Policy Agent",
            "Agent 3",
            {
                "task_id": task_id,
                "current_activity": f"Searching ChromaDB ('loan_policies') for: {query[:90]}",
                "policy_query": query,
                "loan_type_filter": state.get("loan_type"),
            },
        )
        a2_data = (state.get("agent2_result") or {}).get("data", {})
        sub_steps_a3: list[dict[str, Any]] = []

        def _on_a3_step(label: str, detail: str, ms: int | None) -> None:
            sub_steps_a3.append({"label": label, "detail": detail, "ms": ms, "ts": _now_iso()})
            _emit_event(
                state,
                "AGENT_3",
                "IN_PROGRESS",
                "Agent 3 — Payment & Policy Agent",
                "Agent 3",
                {
                    "task_id": task_id,
                    "current_activity": f"{label}: {detail}",
                    "policy_query": query,
                    "vector_store": "ChromaDB (persistent: ./vector_store)",
                    "collection": "loan_policies",
                    "sub_steps": list(sub_steps_a3),
                },
            )

        res = run_payment_policy_agent(
            query=query,
            loan_type=state.get("loan_type"),
            customer_documents=a2_data.get("customer_documents"),
            uploaded_documents=a2_data.get("uploaded_documents"),
            on_step=_on_a3_step,
        )
        state["agent3_result"] = res
        _emit_event(
            state,
            "AGENT_3",
            "COMPLETED" if res["retrieval_status"] == "OK" else "FAILED",
            "Agent 3 — Payment & Policy Agent",
            "Agent 3",
            {
                "task_id": task_id,
                "current_activity": f"Retrieved {len(res['passages'])} policy passage(s) from {len(res['policies_accessed'])} PDF(s)",
                "vector_store": res["vector_store"],
                "collection": res["collection"],
                "retrieval_status": res["retrieval_status"],
                "policies_accessed": res["policies_accessed"],
                "passages": res["passages"],
                "document_verification_findings": res["document_verification_findings"],
                "sub_steps": list(sub_steps_a3),
                "duration_ms": res["duration_ms"],
                "error": res.get("error"),
            },
        )
        _emit_event(
            state,
            "DATA_TRANSFER",
            "COMPLETED",
            "Agent 3 → Agent 1 → Agent 4",
            "Orchestrator Bus",
            {
                "from_agent": "Agent 3 (Payment & Policy)",
                "to_agent": "Agent 1 → Agent 4",
                "task_id": task_id,
                "passages_count": len(res.get("passages", [])),
                "policies_accessed": res["policies_accessed"],
                "final_data_sent": {
                    "policies": res["policies_accessed"],
                    "passages_sent": len(res.get("passages", [])),
                    "doc_findings_sent": len(res.get("document_verification_findings", [])),
                },
                "duration_ms": res["duration_ms"],
            },
        )
        return state

    def agent4_node(state: AgentState) -> AgentState:
        _emit_event(
            state,
            "AGENT_4",
            "IN_PROGRESS",
            "Agent 4 — Loan Servicing Agent",
            "Agent 4",
            {
                "intent": state["intent"],
                "current_activity": f"Running deterministic checks & generating {state['intent']} response via qwen3:8b (no-think)...",
            },
        )
        res = run_loan_servicing_agent(
            db=db,
            customer_id=state["customer_id"],
            user_message=state["user_message"],
            intent=state["intent"],
            loan_type=state.get("loan_type"),
            requested_amount=state.get("requested_amount"),
            requested_tenure=state.get("requested_tenure"),
            proposed_emi=state.get("proposed_emi"),
            agent2_data=state.get("agent2_result") or {},
            agent3_result=state.get("agent3_result") or {},
            viewer_role=state.get("viewer_role", "CUSTOMER"),
        )
        state["final_response"] = res["final_response"]
        state["ui_action"] = res["ui_action"]
        state["action_data"] = res["action_data"]
        state["requires_manager_approval"] = res["requires_manager_approval"]
        state["next_workflow"] = res.get("next_workflow")

        status = (
            "WAITING_FOR_APPROVAL"
            if res["requires_manager_approval"]
            else ("REQUIRES_INPUT" if res["ui_action"] in ("LOAN_TYPE_SELECTION", "AMOUNT_INPUT", "TENURE_INPUT", "DOCUMENT_UPLOAD") else "COMPLETED")
        )
        _emit_event(
            state,
            "AGENT_4",
            status,
            "Agent 4 — Loan Servicing Agent",
            "Agent 4",
            {
                "intent": state["intent"],
                "ui_action": res["ui_action"],
                "calculations": res.get("calculations", {}),
                "requires_manager_approval": res["requires_manager_approval"],
                "response_preview": res["final_response"][:280],
            },
        )
        return state

    def finalize_node(state: AgentState) -> AgentState:
        total_ms = int((time.perf_counter() - state.get("started_at", time.perf_counter())) * 1000)
        _emit_event(
            state,
            "FINAL_RESPONSE",
            "COMPLETED",
            "Final Customer Response",
            "Agent 1",
            {
                "response": state.get("final_response", ""),
                "ui_action": state.get("ui_action", "TEXT"),
                "agents_involved": state.get("agents_required", ["AGENT_1"]),
                "total_execution_ms": total_ms,
                "requires_manager_approval": state.get("requires_manager_approval", False),
            },
        )
        return state

    def route_after_orchestrator(state: AgentState) -> str:
        agents = state.get("agents_required", ["AGENT_1"])
        if "AGENT_2" in agents:
            return "agent_2"
        return "finalize"

    def route_after_agent2(state: AgentState) -> str:
        agents = state.get("agents_required", [])
        if "AGENT_3" in agents:
            return "agent_3"
        return "agent_4"

    graph = StateGraph(AgentState)
    graph.add_node("orchestrator", orchestrator_node)
    graph.add_node("agent_2", agent2_node)
    graph.add_node("agent_3", agent3_node)
    graph.add_node("agent_4", agent4_node)
    graph.add_node("finalize", finalize_node)

    graph.set_entry_point("orchestrator")
    graph.add_conditional_edges("orchestrator", route_after_orchestrator, {"agent_2": "agent_2", "finalize": "finalize"})
    graph.add_conditional_edges("agent_2", route_after_agent2, {"agent_3": "agent_3", "agent_4": "agent_4"})
    graph.add_edge("agent_3", "agent_4")
    graph.add_edge("agent_4", "finalize")
    graph.add_edge("finalize", END)

    return graph.compile()
