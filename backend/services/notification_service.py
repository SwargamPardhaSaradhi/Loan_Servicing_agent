"""Customer notification helper service."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session


def create_notification(
    db: Session,
    customer_id: str,
    notification_type: str,
    message: str,
    related_request_id: str | None = None,
) -> None:
    db.execute(
        text(
            """
            INSERT INTO customer_notifications (customer_id, related_request_id, notification_type, message, read_status)
            VALUES (:cid, :rid, :nt, :msg, FALSE)
            """
        ),
        {"cid": customer_id, "rid": related_request_id, "nt": notification_type, "msg": message[:500]},
    )
