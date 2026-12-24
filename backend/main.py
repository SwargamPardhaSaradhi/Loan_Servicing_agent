"""FastAPI application entrypoint for the Multi-Agent Loan Servicing System."""

from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from backend.api import auth_routes, chat_routes, dashboard_routes, document_routes, loan_routes, manager_routes
from backend.authentication.auth_service import seed_initial_accounts
from backend.config import BASE_DIR, FRONTEND_ORIGIN, OLLAMA_MODEL
from backend.database.connection import check_db_health, db_session, engine


def _apply_safe_migration() -> None:
    mig_path = BASE_DIR / "database" / "migrations" / "001_auth_and_approval_tables.sql"
    if not mig_path.exists():
        return
    raw = mig_path.read_text(encoding="utf-8")
    lines = [ln for ln in raw.splitlines() if not ln.lstrip().startswith("--")]
    stmts = [s.strip() for s in "\n".join(lines).split(";") if s.strip()]
    with engine.begin() as conn:
        for stmt in stmts:
            conn.execute(text(stmt))


@asynccontextmanager
async def lifespan(app: FastAPI):
    if check_db_health():
        try:
            _apply_safe_migration()
            with db_session() as db:
                seed_initial_accounts(db)
        except Exception as exc:
            print(f"[startup warning] DB migration/seed skipped: {exc}")
    else:
        print("[startup warning] MySQL not reachable yet on 127.0.0.1:3306.")
    # Pre-warm embedding model in background so Agent 3 doesn't stall on the first query
    def _warmup_embeddings():
        try:
            from backend.rag.embeddings import get_embedding_model
            get_embedding_model()
            print("[startup] SentenceTransformer embedding model warmed up.")
        except Exception as exc:
            print(f"[startup warning] Embedding warmup skipped: {exc}")
    threading.Thread(target=_warmup_embeddings, daemon=True).start()
    yield


app = FastAPI(
    title="Loan Servicing Agent API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN, "http://127.0.0.1:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_routes.router)
app.include_router(chat_routes.router)
app.include_router(dashboard_routes.router)
app.include_router(document_routes.router)
app.include_router(loan_routes.router)
app.include_router(manager_routes.router)


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "mysql_connected": check_db_health(),
        "ollama_model": OLLAMA_MODEL,
    }
