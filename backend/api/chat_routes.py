"""Chat API routes with real-time Server-Sent Events (SSE) agent execution streaming."""

from __future__ import annotations

import json
import queue
import threading
import time
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.authentication.auth_service import get_current_user, require_customer
from backend.database.connection import SessionLocal, get_db
from backend.orchestration.graph import build_loan_servicing_graph

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    conversation_id: str | None = None
    loan_type: str | None = None
    requested_amount: float | None = None
    requested_tenure: int | None = None
    proposed_emi: float | None = None


def _ensure_conversation(db: Session, user: dict[str, Any], conv_id: str | None) -> str:
    if conv_id:
        row = db.execute(
            text("SELECT conversation_id, customer_id, user_account_id FROM chat_conversations WHERE conversation_id = :cid"),
            {"cid": conv_id},
        ).fetchone()
        if row:
            if row.user_account_id != user["id"] and user["role"] != "BANK_MANAGER":
                raise HTTPException(status_code=403, detail="Unauthorized conversation access.")
            return row.conversation_id

    new_id = f"CONV-{uuid.uuid4().hex[:8].upper()}"
    db.execute(
        text(
            "INSERT INTO chat_conversations (conversation_id, customer_id, user_account_id, status) "
            "VALUES (:cid, :cust, :uid, 'ACTIVE')"
        ),
        {"cid": new_id, "cust": user["customer_id"], "uid": user["id"]},
    )
    db.commit()
    return new_id


@router.post("/new-conversation")
def new_conversation(user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    cid = _ensure_conversation(db, user, None)
    return {"conversation_id": cid, "status": "ACTIVE"}


@router.post("/end-conversation")
def end_conversation(
    conversation_id: str = Query(...),
    user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.execute(
        text("SELECT user_account_id, customer_id FROM chat_conversations WHERE conversation_id = :cid"),
        {"cid": conversation_id},
    ).fetchone()
    if not row or row.user_account_id != user["id"]:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    msg_cnt = db.execute(
        text("SELECT COUNT(*) FROM chat_messages WHERE conversation_id = :cid"), {"cid": conversation_id}
    ).scalar_one()
    summary = f"Conversation {conversation_id} completed for {row.customer_id or user['username']} with {msg_cnt} message(s)."
    db.execute(
        text(
            "UPDATE chat_conversations SET status = 'COMPLETED', summary = :sum, ended_at = NOW() "
            "WHERE conversation_id = :cid"
        ),
        {"sum": summary, "cid": conversation_id},
    )
    db.commit()
    return {"conversation_id": conversation_id, "status": "COMPLETED", "summary": summary}


@router.get("/history")
def get_history(
    conversation_id: str | None = Query(default=None),
    user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not conversation_id:
        row = db.execute(
            text(
                "SELECT conversation_id FROM chat_conversations "
                "WHERE user_account_id = :uid AND status = 'ACTIVE' ORDER BY updated_at DESC LIMIT 1"
            ),
            {"uid": user["id"]},
        ).fetchone()
        if not row:
            return {"conversation_id": None, "messages": []}
        conversation_id = row.conversation_id

    owner = db.execute(
        text("SELECT user_account_id FROM chat_conversations WHERE conversation_id = :cid"),
        {"cid": conversation_id},
    ).fetchone()
    if not owner or owner.user_account_id != user["id"]:
        raise HTTPException(status_code=403, detail="Unauthorized conversation access.")

    rows = db.execute(
        text(
            "SELECT id, request_id, sender_type, message_text, agent_name, ui_action, action_payload, created_at "
            "FROM chat_messages WHERE conversation_id = :cid ORDER BY created_at ASC, id ASC"
        ),
        {"cid": conversation_id},
    ).fetchall()
    messages = []
    for r in rows:
        messages.append(
            {
                "id": r.id,
                "request_id": r.request_id,
                "sender_type": r.sender_type,
                "message": r.message_text,
                "agent_name": r.agent_name,
                "ui_action": r.ui_action,
                "data": json.loads(r.action_payload) if isinstance(r.action_payload, str) else (r.action_payload or {}),
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
        )
    return {"conversation_id": conversation_id, "messages": messages}


def _load_pending_workflow(db: Session, conv_id: str) -> dict[str, Any] | None:
    row = db.execute(
        text("SELECT pending_workflow FROM chat_conversations WHERE conversation_id = :cid"),
        {"cid": conv_id},
    ).fetchone()
    if not row or not row.pending_workflow:
        return None
    if isinstance(row.pending_workflow, str):
        try:
            return json.loads(row.pending_workflow)
        except Exception:
            return None
    return row.pending_workflow


def _save_pending_workflow(db: Session, conv_id: str, wf: dict[str, Any] | None) -> None:
    db.execute(
        text("UPDATE chat_conversations SET pending_workflow = :wf WHERE conversation_id = :cid"),
        {"wf": json.dumps(wf) if wf else None, "cid": conv_id},
    )


@router.post("/message")
def send_message(
    body: ChatMessageRequest,
    user: dict = Depends(require_customer),
    db: Session = Depends(get_db),
):
    """Non-streaming REST endpoint executing the full 4-agent LangGraph pipeline."""
    conv_id = _ensure_conversation(db, user, body.conversation_id)
    req_id = f"REQ-{uuid.uuid4().hex[:8].upper()}"
    pending_wf = _load_pending_workflow(db, conv_id)

    db.execute(
        text(
            "INSERT INTO chat_messages (conversation_id, request_id, sender_type, message_text, ui_action) "
            "VALUES (:cid, :rid, 'CUSTOMER', :txt, 'TEXT')"
        ),
        {"cid": conv_id, "rid": req_id, "txt": body.message},
    )
    db.commit()

    graph = build_loan_servicing_graph(db)
    state_in = {
        "request_id": req_id,
        "conversation_id": conv_id,
        "user_id": user["id"],
        "username": user["username"],
        "customer_id": user["customer_id"],
        "customer_name": user["display_name"],
        "user_message": body.message,
        "pending_workflow": pending_wf,
        "loan_type": body.loan_type,
        "requested_amount": body.requested_amount,
        "requested_tenure": body.requested_tenure,
        "proposed_emi": body.proposed_emi,
        "execution_events": [],
        "started_at": time.perf_counter(),
    }
    final_state = graph.invoke(state_in)

    _save_pending_workflow(db, conv_id, final_state.get("next_workflow"))
    db.execute(
        text(
            "INSERT INTO chat_messages (conversation_id, request_id, sender_type, message_text, agent_name, ui_action, action_payload) "
            "VALUES (:cid, :rid, 'AGENT', :txt, 'Loan Servicing Agent', :uia, :pay)"
        ),
        {
            "cid": conv_id,
            "rid": req_id,
            "txt": final_state.get("final_response", ""),
            "uia": final_state.get("ui_action", "TEXT"),
            "pay": json.dumps(final_state.get("action_data") or {}),
        },
    )
    db.commit()

    return {
        "request_id": req_id,
        "conversation_id": conv_id,
        "message": final_state.get("final_response", ""),
        "ui_action": final_state.get("ui_action", "TEXT"),
        "data": final_state.get("action_data") or {},
        "requires_manager_approval": final_state.get("requires_manager_approval", False),
        "execution_events": final_state.get("execution_events", []),
    }


@router.post("/stream")
def stream_message(
    body: ChatMessageRequest,
    user: dict = Depends(require_customer),
    db: Session = Depends(get_db),
):
    """SSE streaming endpoint emitting live multi-agent execution events in real time."""
    conv_id = _ensure_conversation(db, user, body.conversation_id)
    req_id = f"REQ-{uuid.uuid4().hex[:8].upper()}"

    db.execute(
        text(
            "INSERT INTO chat_messages (conversation_id, request_id, sender_type, message_text, ui_action) "
            "VALUES (:cid, :rid, 'CUSTOMER', :txt, 'TEXT')"
        ),
        {"cid": conv_id, "rid": req_id, "txt": body.message},
    )
    db.commit()

    event_q: queue.Queue[dict[str, Any] | None] = queue.Queue()
    result_holder: dict[str, Any] = {}

    def _run_graph() -> None:
        worker_db = SessionLocal()
        try:
            pending_wf = _load_pending_workflow(worker_db, conv_id)
            graph = build_loan_servicing_graph(worker_db)
            state_in = {
                "request_id": req_id,
                "conversation_id": conv_id,
                "user_id": user["id"],
                "username": user["username"],
                "customer_id": user["customer_id"],
                "customer_name": user["display_name"],
                "user_message": body.message,
                "pending_workflow": pending_wf,
                "loan_type": body.loan_type,
                "requested_amount": body.requested_amount,
                "requested_tenure": body.requested_tenure,
                "proposed_emi": body.proposed_emi,
                "execution_events": [],
                "emit": lambda evt: event_q.put(evt),
                "started_at": time.perf_counter(),
            }
            final_state = graph.invoke(state_in)
            _save_pending_workflow(worker_db, conv_id, final_state.get("next_workflow"))
            worker_db.execute(
                text(
                    "INSERT INTO chat_messages (conversation_id, request_id, sender_type, message_text, agent_name, ui_action, action_payload) "
                    "VALUES (:cid, :rid, 'AGENT', :txt, 'Loan Servicing Agent', :uia, :pay)"
                ),
                {
                    "cid": conv_id,
                    "rid": req_id,
                    "txt": final_state.get("final_response", ""),
                    "uia": final_state.get("ui_action", "TEXT"),
                    "pay": json.dumps(final_state.get("action_data") or {}),
                },
            )
            worker_db.commit()
            result_holder["payload"] = {
                "request_id": req_id,
                "conversation_id": conv_id,
                "message": final_state.get("final_response", ""),
                "ui_action": final_state.get("ui_action", "TEXT"),
                "data": final_state.get("action_data") or {},
                "requires_manager_approval": final_state.get("requires_manager_approval", False),
            }
        except Exception as exc:
            worker_db.rollback()
            event_q.put(
                {
                    "event_id": f"EVT-ERR-{uuid.uuid4().hex[:6]}",
                    "request_id": req_id,
                    "timestamp": datetime.now().isoformat(timespec="milliseconds"),
                    "event_type": "ERROR",
                    "agent": "System",
                    "title": "Execution Error",
                    "status": "FAILED",
                    "payload": {"error": str(exc)},
                }
            )
            result_holder["payload"] = {
                "request_id": req_id,
                "conversation_id": conv_id,
                "message": f"Sorry, an error occurred while processing your request: {exc}",
                "ui_action": "ERROR",
                "data": {},
                "requires_manager_approval": False,
            }
        finally:
            worker_db.close()
            event_q.put(None)

    t = threading.Thread(target=_run_graph, daemon=True)
    t.start()

    def sse_gen():
        yield f"event: meta\ndata: {json.dumps({'request_id': req_id, 'conversation_id': conv_id})}\n\n"
        while True:
            item = event_q.get()
            if item is None:
                break
            yield f"event: step\ndata: {json.dumps(item, default=str)}\n\n"
        yield f"event: done\ndata: {json.dumps(result_holder.get('payload', {}), default=str)}\n\n"

    return StreamingResponse(sse_gen(), media_type="text/event-stream")
