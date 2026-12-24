"""Authentication service: JWT HTTP-only cookies, RBAC, and account seeding."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.config import COOKIE_SECURE, JWT_ALGORITHM, JWT_EXPIRE_MINUTES, JWT_SECRET_KEY
from backend.database.connection import get_db
from backend.authentication.password_service import hash_password, verify_password

SESSION_COOKIE_NAME = "lsa_session"

# Initial development accounts (hashed with bcrypt before storage)
INITIAL_ACCOUNTS = [
    ("aarav001", "Aarav@Demo2026!", "Aarav Sharma", "CUSTOMER", "CUST001"),
    ("meera002", "Meera@Demo2026!", "Meera Reddy", "CUSTOMER", "CUST002"),
    ("rohan003", "Rohan@Demo2026!", "Rohan Verma", "CUSTOMER", "CUST003"),
    ("sana004", "Sana@Demo2026!", "Sana Khan", "CUSTOMER", "CUST004"),
    ("bankmanager001", "Manager@Demo2026!", "Bank Loan Manager", "BANK_MANAGER", None),
]


def seed_initial_accounts(db: Session) -> None:
    """Idempotently insert initial dev accounts using bcrypt hashes."""
    for username, plain_pw, display_name, role, customer_id in INITIAL_ACCOUNTS:
        exists = db.execute(
            text("SELECT id FROM user_accounts WHERE username = :u"), {"u": username}
        ).fetchone()
        if exists:
            continue
        pw_hash = hash_password(plain_pw)
        db.execute(
            text(
                """
                INSERT INTO user_accounts (username, password_hash, display_name, role, customer_id, is_active, must_change_password)
                VALUES (:u, :ph, :dn, :r, :cid, TRUE, FALSE)
                """
            ),
            {"u": username, "ph": pw_hash, "dn": display_name, "r": role, "cid": customer_id},
        )
    db.commit()


def create_access_token(user: dict[str, Any]) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user["id"]),
        "username": user["username"],
        "role": user["role"],
        "customer_id": user["customer_id"],
        "display_name": user["display_name"],
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=JWT_EXPIRE_MINUTES)).timestamp()),
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        max_age=JWT_EXPIRE_MINUTES * 60,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")


def authenticate_user(db: Session, username: str, password: str) -> dict[str, Any] | None:
    row = db.execute(
        text(
            """
            SELECT id, username, password_hash, display_name, role, customer_id, is_active, must_change_password
            FROM user_accounts WHERE username = :u
            """
        ),
        {"u": username.strip()},
    ).fetchone()
    if not row:
        return None
    if not row.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is inactive.")
    if not verify_password(password, row.password_hash):
        return None
    db.execute(
        text("UPDATE user_accounts SET last_login_at = NOW() WHERE id = :id"),
        {"id": row.id},
    )
    db.execute(
        text(
            """
            INSERT INTO audit_logs (audit_id, customer_id, action_type, table_name, record_id, performed_by, description)
            VALUES (:aid, :cid, 'USER_LOGIN', 'user_accounts', :rec, :by, :descr)
            """
        ),
        {
            "aid": f"AUD-LOG-{int(datetime.now().timestamp() * 1000)}",
            "cid": row.customer_id,
            "rec": str(row.id),
            "by": row.username,
            "descr": f"Authenticated login for role {row.role}.",
        },
    )
    db.commit()
    return {
        "id": row.id,
        "username": row.username,
        "display_name": row.display_name,
        "role": row.role,
        "customer_id": row.customer_id,
        "must_change_password": bool(row.must_change_password),
    }


def _extract_token(request: Request) -> str | None:
    cookie_tok = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_tok:
        return cookie_tok
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


def get_current_user(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    token = _extract_token(request)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    try:
        payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session.")

    user_id = int(payload["sub"])
    row = db.execute(
        text(
            "SELECT id, username, display_name, role, customer_id, is_active, must_change_password "
            "FROM user_accounts WHERE id = :id"
        ),
        {"id": user_id},
    ).fetchone()
    if not row or not row.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account not active.")

    return {
        "id": row.id,
        "username": row.username,
        "display_name": row.display_name,
        "role": row.role,
        "customer_id": row.customer_id,
        "must_change_password": bool(row.must_change_password),
    }


def require_customer(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] != "CUSTOMER" or not user["customer_id"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Customer role required.")
    return user


def require_manager(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] != "BANK_MANAGER":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Bank Manager role required.")
    return user
