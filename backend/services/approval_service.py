"""Bank manager approval authority workflow with audit trail & idempotency."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.services.notification_service import create_notification


def create_approval_request(
    db: Session,
    customer_id: str,
    request_type: str,
    requested_change: str,
    proposed_values: dict[str, Any],
    evidence_reference: dict[str, Any],
    calculation_reference: dict[str, Any],
    agent_recommendation: str,
    application_id: str | None = None,
    loan_id: str | None = None,
    servicing_request_id: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    if idempotency_key:
        existing = db.execute(
            text("SELECT approval_request_id, approval_status FROM approval_requests WHERE idempotency_key = :k"),
            {"k": idempotency_key},
        ).fetchone()
        if existing:
            return {"approval_request_id": existing.approval_request_id, "approval_status": existing.approval_status, "duplicate": True}

    mgr = db.execute(
        text("SELECT id FROM user_accounts WHERE role = 'BANK_MANAGER' AND is_active = TRUE LIMIT 1")
    ).fetchone()
    mgr_id = mgr.id if mgr else None

    appr_id = f"APPR-{uuid.uuid4().hex[:8].upper()}"
    db.execute(
        text(
            """
            INSERT INTO approval_requests (
                approval_request_id, customer_id, application_id, loan_id, servicing_request_id,
                request_type, requested_change, proposed_values, evidence_reference,
                calculation_reference, agent_recommendation, assigned_manager_id,
                approval_status, idempotency_key
            ) VALUES (
                :aid, :cid, :appid, :lid, :srid,
                :rt, :rc, :pv, :er,
                :cr, :rec, :mid,
                'PENDING_MANAGER_APPROVAL', :idem
            )
            """
        ),
        {
            "aid": appr_id,
            "cid": customer_id,
            "appid": application_id,
            "lid": loan_id,
            "srid": servicing_request_id,
            "rt": request_type,
            "rc": requested_change[:500],
            "pv": json.dumps(proposed_values),
            "er": json.dumps(evidence_reference),
            "cr": json.dumps(calculation_reference),
            "rec": agent_recommendation[:500],
            "mid": mgr_id,
            "idem": idempotency_key or f"IDEM-{appr_id}",
        },
    )
    db.execute(
        text(
            """
            INSERT INTO audit_logs (audit_id, customer_id, action_type, table_name, record_id, performed_by, description)
            VALUES (:aid, :cid, 'APPROVAL_REQUEST_CREATED', 'approval_requests', :rec, 'LOAN_SERVICING_AGENT', :descr)
            """
        ),
        {
            "aid": f"AUD-{uuid.uuid4().hex[:8].upper()}",
            "cid": customer_id,
            "rec": appr_id,
            "descr": f"Created {request_type} approval request {appr_id}: {requested_change[:200]}",
        },
    )
    create_notification(
        db, customer_id, "APPROVAL_PENDING",
        f"Your {request_type.replace('_', ' ').title()} request ({appr_id}) has been submitted for Bank Manager approval.",
        appr_id,
    )
    db.commit()
    return {"approval_request_id": appr_id, "approval_status": "PENDING_MANAGER_APPROVAL", "duplicate": False}


def decide_approval(
    db: Session,
    manager_user: dict[str, Any],
    approval_request_id: str,
    action: str,
    comments: str | None = None,
) -> dict[str, Any]:
    """Authorized bank manager action: APPROVED, REJECTED, or INFO_REQUESTED."""
    if action in ("REJECTED", "INFO_REQUESTED") and not (comments and comments.strip()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Comments/reason are required when action is {action}.",
        )

    req = db.execute(
        text("SELECT * FROM approval_requests WHERE approval_request_id = :aid FOR UPDATE"),
        {"aid": approval_request_id},
    ).fetchone()
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
    if req.approval_status not in ("PENDING_MANAGER_APPROVAL", "INFO_REQUESTED"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Approval request is already finalized with status {req.approval_status}.",
        )

    db.execute(
        text(
            "UPDATE approval_requests SET approval_status = :st, manager_comments = :cm, reviewed_at = NOW() "
            "WHERE approval_request_id = :aid"
        ),
        {"st": action, "cm": comments, "aid": approval_request_id},
    )
    db.execute(
        text(
            "INSERT INTO approval_history (approval_request_id, manager_user_id, action, comments) "
            "VALUES (:aid, :mid, :act, :cm)"
        ),
        {"aid": approval_request_id, "mid": manager_user["id"], "act": action, "cm": comments},
    )

    # Propagate authorized decision to linked loan_application or servicing_request
    if req.application_id:
        if action == "APPROVED":
            db.execute(
                text("UPDATE loan_applications SET application_status = 'APPROVED', decision_date = CURDATE() WHERE application_id = :id"),
                {"id": req.application_id},
            )
        elif action == "REJECTED":
            db.execute(
                text("UPDATE loan_applications SET application_status = 'REJECTED', decision_date = CURDATE(), rejection_reason = :r WHERE application_id = :id"),
                {"id": req.application_id, "r": comments},
            )
        elif action == "INFO_REQUESTED":
            db.execute(
                text("UPDATE loan_applications SET application_status = 'PENDING_DOCUMENTS' WHERE application_id = :id"),
                {"id": req.application_id},
            )

    if req.servicing_request_id:
        db.execute(
            text("UPDATE servicing_requests SET request_status = :st WHERE request_id = :id"),
            {"st": action, "id": req.servicing_request_id},
        )
        # Apply authorized EMI modification only on manager approval
        if action == "APPROVED" and req.request_type == "EMI_MODIFICATION" and req.loan_id:
            pv = json.loads(req.proposed_values) if isinstance(req.proposed_values, str) else (req.proposed_values or {})
            if "proposed_emi" in pv:
                db.execute(
                    text("UPDATE loans SET emi_amount = :emi WHERE loan_id = :lid AND customer_id = :cid"),
                    {"emi": pv["proposed_emi"], "lid": req.loan_id, "cid": req.customer_id},
                )

    db.execute(
        text(
            """
            INSERT INTO audit_logs (audit_id, customer_id, action_type, table_name, record_id, performed_by, description)
            VALUES (:aid, :cid, :at, 'approval_requests', :rec, :by, :descr)
            """
        ),
        {
            "aid": f"AUD-{uuid.uuid4().hex[:8].upper()}",
            "cid": req.customer_id,
            "at": f"MANAGER_{action}",
            "rec": approval_request_id,
            "by": manager_user["username"],
            "descr": f"Manager {manager_user['username']} marked {approval_request_id} as {action}. Reason: {comments or 'N/A'}",
        },
    )
    msg_map = {
        "APPROVED": f"Good news! Your request ({approval_request_id}) has been APPROVED by the Bank Manager.",
        "REJECTED": f"Your request ({approval_request_id}) was REJECTED by the Bank Manager. Reason: {comments}",
        "INFO_REQUESTED": f"The Bank Manager requested more information for ({approval_request_id}): {comments}",
    }
    create_notification(db, req.customer_id, f"MANAGER_{action}", msg_map[action], approval_request_id)
    db.commit()

    return {
        "approval_request_id": approval_request_id,
        "approval_status": action,
        "manager_comments": comments,
        "reviewed_by": manager_user["username"],
        "reviewed_at": datetime.now().isoformat(),
    }
