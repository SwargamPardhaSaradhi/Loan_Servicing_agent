# Sparx Loan Servicing Agent — Technical Architecture & Documentation

**Sparx Loan Servicing Agent** is a full-stack, multi-agent AI **Loan Servicing, Underwriting, and Portfolio Management Platform**. It combines **React (Vite)**, **FastAPI**, **LangGraph**, **MySQL 8.0**, **ChromaDB RAG**, **PyMuPDF (`fitz`)**, and local **Ollama (`qwen3:8b`)** with strict deterministic financial guardrails and role-based access control.

> **Disclaimer:** This is a local demonstration and development environment. All customer identities, salaries, credit scores, loan accounts, transactions, and identity documents are synthetic test records.

---

## Table of Contents

1. [Layered System Architecture](#1-layered-system-architecture)
2. [Frontend Navigation & Page Flow](#2-frontend-navigation--page-flow)
3. [Authentication, KYC Registration & RBAC Flow](#3-authentication-kyc-registration--rbac-flow)
4. [4-Agent LangGraph Orchestration & Live SSE Pipeline](#4-4-agent-langgraph-orchestration--live-sse-pipeline)
5. [RAG Policy Ingestion & Document Verification Pipeline](#5-rag-policy-ingestion--document-verification-pipeline)
6. [12-Stage Deterministic Underwriting & Manager Approval Flow](#6-12-stage-deterministic-underwriting--manager-approval-flow)
7. [Dynamic Loan Product Creation Flow](#7-dynamic-loan-product-creation-flow)
8. [Core MySQL Entity-Relationship Diagram](#8-core-mysql-entity-relationship-diagram)
9. [Project Directory Structure & Module Guide](#9-project-directory-structure--module-guide)
10. [AI Models & Core Stack](#10-ai-models--core-stack)
11. [Setup & Execution Instructions](#11-setup--execution-instructions)
12. [Demo Accounts](#12-demo-accounts)
13. [Complete API Reference](#13-complete-api-reference)
14. [Security, Privacy & Design Principles](#14-security-privacy--design-principles)

---

## 1. Layered System Architecture

```mermaid
flowchart TB
    subgraph Client["1. Client Layer — React 18 + Vite (:5173)"]
        Home["Home Page<br/>(Agents & AI Stack Modals)"]
        AuthUI["Login & KYC Sign Up<br/>(Split Emerald/Porcelain UI)"]
        CustUI["Customer Portal<br/>(6 Pages + Profile + Settings)"]
        MgrUI["Bank Manager Portal<br/>(6 Pages + Pop-Up PDF Viewer)"]
    end

    subgraph API["2. API & Security Layer — FastAPI (:8000)"]
        MW["CORS + HttpOnly JWT Cookies + bcrypt"]
        RAuth["auth_routes.py"]
        RChat["chat_routes.py (REST + SSE)"]
        RDash["dashboard_routes.py"]
        RDoc["document_routes.py"]
        RLoan["loan_routes.py"]
        RMgr["manager_routes.py"]
    end

    subgraph Agents["3. Multi-Agent Orchestration — LangGraph"]
        A1["Agent 1: Orchestrator<br/>(Intent · Privacy · Chit-Chat)"]
        A2["Agent 2: Customer & Loan<br/>(Read-Only SQL Investigator)"]
        A3["Agent 3: Payment & Policy<br/>(RAG + Doc Verification)"]
        A4["Agent 4: Loan Servicing<br/>(Deterministic Synthesis)"]
        A1 --> A2
        A1 --> A3
        A2 --> A4
        A3 --> A4
    end

    subgraph Services["4. Deterministic Core & AI Services"]
        UW["underwriting_service.py<br/>(12-Stage Rule Engine)"]
        EMI["emi_calculator.py<br/>(Reducing-Balance Math)"]
        PDF["report_pdf_service.py<br/>(fitz.Story A4 Dossiers)"]
        DOC["document_service.py<br/>(PyMuPDF + Tesseract OCR)"]
        LLM["llm_client.py<br/>(Ollama qwen3:8b · no-think)"]
    end

    subgraph Data["5. Persistence & Storage Layer"]
        DB[("MySQL 8.0<br/>loan_servicing_agent<br/>27 Tables")]
        VDB[("ChromaDB<br/>./vector_store<br/>loan_policies")]
        FS["Local Filesystem<br/>storage/customer_documents/<br/>storage/policies/<br/>storage/manager_reports/"]
    end

    Client -->|"REST JSON / FormData / SSE"| MW
    MW --> RAuth & RChat & RDash & RDoc & RLoan & RMgr
    RChat --> A1
    RMgr -->|"viewer_role=BANK_MANAGER"| A1
    RDoc --> DOC
    RLoan --> UW & PDF
    RAuth --> DOC & DB
    RDash --> DB & FS
    A2 --> DB
    A3 --> VDB & DOC
    A4 --> UW & EMI & LLM
    PDF --> FS
```

---

## 2. Frontend Navigation & Page Flow

The application separates unauthenticated marketing/onboarding views from isolated **Customer** and **Bank Manager** workspaces. Both portals support **Obsidian Zinc Dark Mode** and **Porcelain Light Mode** with a collapsible icon-rail sidebar (`74px ↔ 248px`).

```mermaid
flowchart LR
    Entry["http://127.0.0.1:5173/"] --> Home["Home Page (Home.jsx)<br/>• 4 Clickable Agent Modals<br/>• 8 Clickable AI Stack Modals<br/>• Theme Toggle"]
    Home -->|"Sign in"| Login["Login (Login.jsx)<br/>• Show/Hide Password<br/>• Demo Autofill Accordion"]
    Home -->|"Create account"| Reg["Sign Up (Login.jsx)<br/>• Aadhaar + PAN Upload<br/>• Live AI/RAG Progress"]

    Login -->|"Role: CUSTOMER"| CP["CustomerPortal.jsx"]
    Login -->|"Role: BANK_MANAGER"| MP["ManagerPortal.jsx"]

    subgraph CustomerPages["Customer Portal"]
        C1["1. Overview Dashboard<br/>KPIs & Recharts Graphs"]
        C2["2. AI Assistant<br/>Streaming Chat + 6-Tab Pipeline"]
        C3["3. My Loans & Details<br/>Balances, Progress & Actions"]
        C4["4. Transactions & EMI<br/>Filters, Search & Schedule"]
        C5["5. My Documents<br/>Styled Upload + Pop-Up Preview"]
        C6["6. Applications & Reports<br/>History & P&I Summary"]
        C7["Profile (Avatar Menu)<br/>Info, Employment, Alerts"]
        C8["Settings (Avatar Menu)<br/>Edit Profile, Theme, Password"]
    end

    subgraph ManagerPages["Bank Manager Portal"]
        M1["1. Overview Dashboard<br/>Portfolio KPIs & 4 Charts"]
        M2["2. Customer Management<br/>360° Tabs & PDF Pop-Up"]
        M3["3. Loan Management<br/>Dynamic Products + Policy PDF"]
        M4["4. Payments & Collections<br/>Overdue & History"]
        M5["5. Applications & Approvals<br/>Bullet Rationale + PDF Modal"]
        M6["6. Reports & Agent Monitor<br/>Read-Only AI + 6-Tab Pipeline"]
    end

    CP --> CustomerPages
    MP --> ManagerPages
```

---

## 3. Authentication, KYC Registration & RBAC Flow

All routes use **HttpOnly JWT session cookies** (never exposing tokens to `localStorage`) and **bcrypt** password hashing. Every database query strictly derives `customer_id` from the authenticated backend session.

```mermaid
sequenceDiagram
    actor U as New / Existing User
    participant FE as React Frontend
    participant AR as auth_routes.py
    participant DS as document_service.py
    participant RAG as ChromaDB (loan_policies)
    participant DB as MySQL 8.0

    Note over U,DB: New Customer Registration Flow
    U->>FE: Enter details + upload Aadhaar & PAN
    FE->>AR: POST /api/auth/register (multipart FormData)
    AR->>DS: extract_text_from_file() (PyMuPDF / OCR fallback)
    AR->>RAG: retrieve_policy_passages("PAN Aadhaar verification")
    AR->>AR: Match extracted name & doc type against form inputs
    alt Both Aadhaar & PAN Match
        AR->>DB: INSERT customers, user_accounts (bcrypt), uploaded_documents, audit_logs
        AR-->>FE: { status: "VERIFIED", customer_id, username }
    else Mismatch or Unreadable
        AR-->>FE: { status: "REJECTED", retry_allowed: true, checks }
    end

    Note over U,DB: Login & RBAC Enforcement
    U->>FE: Submit username & password
    FE->>AR: POST /api/auth/login
    AR->>DB: Verify bcrypt hash & account status
    AR-->>FE: Set-Cookie: session_token (HttpOnly, SameSite=Lax)
    FE->>AR: Customer calls /api/manager/*
    AR-->>FE: 403 Forbidden ("Bank Manager role required.")
```

---

## 4. 4-Agent LangGraph Orchestration & Live SSE Pipeline

`backend/orchestration/graph.py` compiles a typed `StateGraph(AgentState)` that emits real-time Server-Sent Events (`CUSTOMER_QUERY`, `ORCHESTRATOR`, `AGENT_2`, `AGENT_3`, `DATA_TRANSFER`, `AGENT_4`, `FINAL_RESPONSE`) rendered by `LiveExecutionFlow.jsx`.

```mermaid
flowchart LR
    Q["Customer / Manager<br/>Query (SSE)"] --> A1

    subgraph A1Box["Agent 1 — Orchestrator"]
        A1["orchestrator_agent.py"]
        PG["Cross-Customer Privacy Guard"]
        CC["Casual Chit-Chat<br/>(Direct qwen3:8b reply)"]
        END1["Thank-You / Goodbye<br/>(Auto-End Conversation)"]
    end

    A1 --> PG
    PG -->|"Other customer referenced"| DENY["Immediate Refusal<br/>(Agent 2 Skipped)"]
    PG -->|"Casual greeting / joke"| CC
    PG -->|"Thanks / Bye"| END1
    PG -->|"Banking / Loan / Policy"| FORK(("Parallel<br/>Dispatch"))

    FORK --> A2["Agent 2 — Customer & Loan<br/>• Parameterized read-only SQL<br/>• Income, credit, loans, schedule<br/>• Reconciles attempts vs ledger<br/>• Returns masked SQL + rows"]
    FORK --> A3["Agent 3 — Payment & Policy<br/>• all-MiniLM-L6-v2 query embed<br/>• ChromaDB cosine search<br/>• Sub-step timing callbacks<br/>• Maps uploaded vs required docs"]

    A2 --> MERGE(("Orchestrator<br/>Bus"))
    A3 --> MERGE

    MERGE --> A4["Agent 4 — Loan Servicing<br/>• CUSTOMER mode: deterministic<br/>  checks, EMI math, UI widgets<br/>• BANK_MANAGER mode: strictly<br/>  read-only 3rd-person briefing"]
    A4 --> OUT["Final Response +<br/>6-Tab Observability Trace"]
```

### Key Agent Modes
- **Customer Mode (`viewer_role="CUSTOMER"`):** Guides loan applications (`LOAN_TYPE_SELECTION → AMOUNT_INPUT → TENURE_INPUT → DOCUMENT_UPLOAD → LOAN_PROPOSAL`), calculates EMI options, answers account questions, enforces privacy, and supports polite auto-end.
- **Bank Manager Mode (`viewer_role="BANK_MANAGER"`):** Strictly **read-only Customer Intelligence** — answers questions about any selected customer in third person and **never** renders loan-taking, upload, or modification widgets.

---

## 5. RAG Policy Ingestion & Document Verification Pipeline

```mermaid
flowchart LR
    subgraph Ingestion["Policy PDF Ingestion (rag/ingestion.py)"]
        P1["storage/policies/*.pdf<br/>(Personal, Vehicle, Home, Custom)"] --> P2["PyMuPDF Page Extraction<br/>(preserves page & section)"]
        P2 --> P3["Text Chunking<br/>with Metadata"]
        P3 --> P4["all-MiniLM-L6-v2<br/>(384-d Embeddings)"]
        P4 --> P5[("ChromaDB<br/>collection: loan_policies")]
    end

    subgraph DocCheck["Upload Validation (services/document_service.py)"]
        U1["Uploaded PDF / JPG / PNG"] --> U2["PyMuPDF Text Extract<br/>(Tesseract OCR fallback)"]
        U2 --> U3["ChromaDB Policy Retrieval"]
        U3 --> U4["qwen3:8b (no-think)<br/>Content Validation"]
        U4 --> U5["Deterministic Guardrails"]
        U5 --> V1["AVAILABLE_AND_VERIFIED"]
        U5 --> V2["REJECTED"]
        U5 --> V3["TEST_ONLY_UNVERIFIED<br/>(Test PAN / Aadhaar)"]
    end
```

---

## 6. 12-Stage Deterministic Underwriting & Manager Approval Flow

The LLM **never** overrides deterministic eligibility rules, debt-to-income ratios, or approval authority.

```mermaid
flowchart TD
    Start["Customer Requests Loan"] --> S1["1–3. Profile, Age & Tenure Rules"]
    S1 --> S2["4–6. Income, Employment & Salary Credit History"]
    S2 --> S3["7–9. Credit Score, Trend & Bureau Delinquencies"]
    S3 --> S4["10–12. Repayment Reconciliation, Overdue & Post-Loan DTI"]

    S4 -->|"Mandatory Failure"| INEL["INELIGIBLE<br/>Stop immediately — do NOT ask for documents"]
    S4 -->|"Missing DB Records"| INSUF["INSUFFICIENT_INFORMATION<br/>Never invent a failure"]
    S4 -->|"Passes, Risk Flags"| HR["HIGH_RISK_MANUAL_REVIEW<br/>Escalate with risk flags"]
    S4 -->|"Passes, Missing Docs"| COND["CONDITIONALLY_ELIGIBLE<br/>Request ONLY missing docs"]
    COND --> UP["Upload & Verify Docs"] --> S4

    S4 -->|"All Checks + Docs Pass"| PROP["LOAN_PROPOSAL Card<br/>• Live Max Safe EMI Bar<br/>• Tenure Slider (-12m/-6m/+6m/+12m)<br/>• Editable Amount & Desired EMI<br/>• Auto-checks Post-Loan DTI"]
    PROP -->|"Confirm & Submit"| SUB["POST /api/loan-applications<br/>• Creates loan_applications row<br/>• Generates styled A4 PDF Dossier<br/>• Saves to storage/manager_reports/<br/>• Auto-closes & opens fresh chat"]
    SUB --> QUEUE["Manager Approval Queue<br/>• Green Eligible / Amber / Red Banner<br/>• Color-Coded Bullet Rationale<br/>• Pop-Up Inline PDF Viewer (✕)"]
    HR --> QUEUE
    QUEUE --> D1["APPROVED"]
    QUEUE --> D2["REJECTED (reason required)"]
    QUEUE --> D3["INFO_REQUESTED (reason required)"]
```

---

## 7. Dynamic Loan Product Creation Flow

Bank Managers are not limited to Personal, Vehicle, and Home loans. Widening `loan_type` to `VARCHAR(40)` (`database/migrations/002_dynamic_loan_types.sql`) lets managers add custom products (e.g., `EDUCATION`, `GOLD`, `BUSINESS`) that take effect immediately across the platform.

```mermaid
flowchart LR
    M["Bank Manager UI<br/>(+ Add Loan Product Modal)"] -->|"POST /api/manager/loan-products"| API["manager_routes.py"]
    API --> R1["INSERT loan_eligibility_rules<br/>(Income, Score, DTI, Tenure, [RATE:x%])"]
    API --> R2["INSERT loan_document_requirements<br/>(Selected Mandatory Docs)"]
    API --> R3["Optional Policy PDF Upload<br/>→ storage/policies/"]
    R3 --> R4["Re-index ChromaDB<br/>ingest_policies(force=True)"]
    R1 & R2 & R4 --> LIVE["Immediately Live In:<br/>• Chatbot Available Loans<br/>• LOAN_TYPE_SELECTION Buttons<br/>• 12-Stage Underwriting Engine"]
```

---

## 8. Core MySQL Entity-Relationship Diagram

```mermaid
erDiagram
    customers ||--o{ customer_employment : has
    customers ||--o{ customer_income_transactions : earns
    customers ||--o{ credit_assessments : assessed_by
    credit_assessments ||--o{ credit_report_accounts : details
    customers ||--o{ loan_applications : submits
    loan_applications ||--o| loans : sanctioned_as
    customers ||--o{ loans : holds
    loans ||--o{ repayment_schedule : scheduled_with
    loans ||--o{ loan_payments : receives
    loans ||--o{ loan_transactions : posts
    customers ||--o{ customer_documents : owns
    document_types ||--o{ customer_documents : classifies
    document_types ||--o{ loan_document_requirements : requires
    customers ||--o{ uploaded_documents : uploads
    customers ||--o{ approval_requests : triggers
    approval_requests ||--o{ approval_history : audited_by
    customers ||--o| user_accounts : authenticates
```

The database (`loan_servicing_agent`) contains **27 tables total**: 18 core banking/servicing tables from `schema.sql` plus 9 additive auth, chat, upload, approval, notification, and servicing tables from `001_auth_and_approval_tables.sql`.

---

## 9. Project Directory Structure & Module Guide

```text
LoanServicing/
├── .env                              # DB credentials, Ollama model & JWT secret
├── .gitignore
├── README.md                         # This architecture & technical guide
├── backend/
│   ├── main.py                       # FastAPI app, CORS, migration, embedding warmup
│   ├── config.py                     # Env config, paths & reference date
│   ├── agents/
│   │   ├── llm_client.py             # Direct Ollama /api/chat (qwen3:8b, think: false)
│   │   ├── orchestrator_agent.py     # Agent 1: Intent, casual chit-chat, privacy guard
│   │   ├── customer_loan_agent.py    # Agent 2: Read-only parameterized MySQL queries
│   │   ├── payment_policy_agent.py   # Agent 3: ChromaDB RAG + sub-step callbacks
│   │   └── loan_servicing_agent.py   # Agent 4: Underwriting, dynamic loans & Manager mode
│   ├── api/
│   │   ├── auth_routes.py            # /login, /logout, /me, /register, /change-password
│   │   ├── chat_routes.py            # /api/chat/message, /stream (SSE), /end-conversation
│   │   ├── dashboard_routes.py       # /dashboard/summary, PATCH /profile, doc download
│   │   ├── document_routes.py        # /documents/upload, list & status
│   │   ├── loan_routes.py            # /loan-applications & /servicing-requests
│   │   └── manager_routes.py         # Dashboard, analytics, PDFs, ask, approvals, products
│   ├── authentication/
│   │   ├── auth_service.py           # JWT HttpOnly cookies & RBAC dependencies
│   │   └── password_service.py       # bcrypt hashing
│   ├── database/
│   │   └── connection.py             # SQLAlchemy engine & session dependency
│   ├── orchestration/
│   │   ├── graph.py                  # LangGraph StateGraph + privacy guard + SSE emitter
│   │   └── state.py                  # Typed AgentState definition
│   ├── rag/
│   │   ├── embeddings.py             # SentenceTransformer ('all-MiniLM-L6-v2')
│   │   ├── ingestion.py              # Policy PDF chunking into ChromaDB
│   │   └── retrieval.py              # Cosine similarity search with timing callbacks
│   └── services/
│       ├── approval_service.py       # Manager decisions & propagation to loans/apps
│       ├── document_service.py       # PyMuPDF / Tesseract extraction & AI validation
│       ├── eligibility_service.py    # Eligibility helper utilities
│       ├── emi_calculator.py         # Exact reducing-balance EMI & recommendations
│       ├── notification_service.py   # Customer notification persistence
│       ├── report_pdf_service.py     # fitz.Story multi-page A4 underwriting PDF builder
│       └── underwriting_service.py   # Strict 12-stage deterministic engine
├── database/
│   ├── schema.sql                    # Original 18-table schema
│   ├── seed_data.sql                 # Synthetic customers, loans, histories & policies
│   ├── sample_queries.sql            # Diagnostic SQL queries
│   └── migrations/
│       ├── 001_auth_and_approval_tables.sql
│       └── 002_dynamic_loan_types.sql
├── frontend/
│   ├── index.html
│   ├── package.json
│   └── src/
│       ├── App.jsx                   # Routes Home / Login / CustomerPortal / ManagerPortal
│       ├── index.css                 # Obsidian Zinc Dark + Porcelain Light design system
│       ├── main.jsx
│       ├── context/
│       │   ├── AuthContext.jsx       # Session state via /api/auth/me
│       │   └── ThemeContext.jsx      # Persistent dark/light theme switcher
│       ├── services/
│       │   └── api.js                # Cookie-authenticated fetch & SSE stream client
│       ├── components/
│       │   ├── DynamicWidgets.jsx    # Loan selector, Eligibility card, Tenure/EMI slider
│       │   ├── Icons.jsx             # Inline SVG icon library
│       │   ├── LiveExecutionFlow.jsx # 6-tab live multi-agent observability pipeline
│       │   └── MessageText.jsx       # Safe Markdown renderer for chat bubbles
│       └── pages/
│           ├── Home.jsx              # Landing page + clickable Agent & AI Stack modals
│           ├── Login.jsx             # Split editorial Sign In & KYC Registration
│           ├── CustomerPortal.jsx    # 6-page customer workspace + Profile + Settings
│           └── ManagerPortal.jsx     # 6-page manager dashboard + Pop-Up PDF + Products
├── storage/
│   ├── customer_documents/           # Customer-wise document PDFs
│   ├── manager_reports/              # Auto-saved approval dossier PDFs
│   └── policies/                     # Personal, Vehicle, Home & custom policy PDFs
└── vector_store/                     # Persistent ChromaDB vector store
```

---

## 10. AI Models & Core Stack

| Layer | Technology | Details |
|---|---|---|
| **Local LLM** | Ollama `qwen3:8b` | Fast no-think mode (`think: false`, `/no_think`, `keep_alive: "30m"`) |
| **Embeddings** | `all-MiniLM-L6-v2` | 384-d local vectors pre-warmed at FastAPI startup |
| **Alt Embedding** | `nomic-embed-text:latest` | Installed in Ollama for future large-archive indexing |
| **Vector Store** | ChromaDB | Persistent `./vector_store` collection `loan_policies` |
| **Orchestration** | LangGraph `StateGraph` | Parallel fan-out/merge with real-time SSE events |
| **PDF Engine** | PyMuPDF `1.27` (`fitz.Story`) | Text extraction + styled multi-page A4 underwriting dossiers |
| **OCR Fallback** | Tesseract / `pytesseract` | Graceful fallback for scanned image-only documents |
| **Backend** | FastAPI + SQLAlchemy + PyMySQL | Async REST + SSE + strict RBAC |
| **Frontend** | React 18 + Vite 5 + Recharts | Dual theme, responsive sidebar, interactive charts & modals |
| **Database** | MySQL 8.0 | `loan_servicing_agent` (27 tables) |

---

## 11. Setup & Execution Instructions

### Prerequisites
- Python **3.10+**
- Node.js **18+**
- **MySQL 8.0** running on `127.0.0.1:3306` with database `loan_servicing_agent`
- **Ollama** running locally with `qwen3:8b` pulled

### 1. Start the FastAPI Backend (`:8000`)
```powershell
cd LoanServicing
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

### 2. Start the React Frontend (`:5173`)
```powershell
cd LoanServicing\frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

### 3. Open the Platform
Visit **`http://127.0.0.1:5173/`** in your browser.

---

## 12. Demo Accounts

| Role | Name | Customer ID | User ID | Password | Scenario |
|---|---|---|---|---|---|
| `CUSTOMER` | Aarav Sharma | `CUST001` | `aarav001` | `Aarav@Demo2026!` | ₹75k/mo, score 790, active Personal Loan (12/12 on time) |
| `CUSTOMER` | Meera Reddy | `CUST002` | `meera002` | `Meera@Demo2026!` | ₹38k/mo, score 610, active Vehicle Loan with overdue/failed EMIs |
| `CUSTOMER` | Rohan Verma | `CUST003` | `rohan003` | `Rohan@Demo2026!` | ₹95k/mo, score 810, no active loan, pending docs |
| `CUSTOMER` | Sana Khan | `CUST004` | `sana004` | `Sana@Demo2026!` | ₹22k/mo, score 570, no active loan, fails income & credit thresholds |
| `BANK_MANAGER` | Bank Loan Manager | — | `bankmanager001` | `Manager@Demo2026!` | Portfolio analytics, approvals, PDF dossiers, dynamic loan products |

---

## 13. Complete API Reference

| Method & Endpoint | Role | Description |
|---|---|---|
| `GET /api/health` | Public | MySQL & Ollama health check |
| `POST /api/auth/login` | Public | Authenticate & set HttpOnly JWT cookie |
| `POST /api/auth/logout` | Any | Clear session cookie |
| `GET /api/auth/me` | Any | Return authenticated user context |
| `POST /api/auth/register` | Public | New customer signup + AI/RAG Aadhaar & PAN verification |
| `POST /api/auth/change-password` | Any | Change password (verified via bcrypt) |
| `POST /api/auth/forgot-password` | Public | Password reset guidance |
| `POST /api/chat/stream` | Customer | Streaming 4-agent LangGraph execution (SSE) |
| `POST /api/chat/message` | Customer | Non-streaming 4-agent chat endpoint |
| `POST /api/chat/end-conversation` | Customer | End active conversation cleanly |
| `GET /api/dashboard/summary` | Customer | Isolated KPIs, loans, schedule, payments, transactions & alerts |
| `PATCH /api/dashboard/profile` | Customer | Update own contact details (audit logged) |
| `POST /api/documents/upload` | Customer | Upload + PyMuPDF/OCR + RAG/AI validation |
| `GET /api/documents` | Customer | List existing & uploaded documents |
| `GET /api/documents/{id}/download?inline=1` | Customer | Owner-only inline preview / download |
| `POST /api/loan-applications` | Customer | Run underwriting, save app & generate Manager PDF dossier |
| `POST /api/servicing-requests` | Customer | Submit EMI modification request |
| `GET /api/manager/dashboard/stats` | Manager | Portfolio KPIs & recent collections |
| `GET /api/manager/analytics` | Manager | Charts, loans, payments, applications & audit logs |
| `GET /api/manager/customers?q=...` | Manager | Search customers |
| `GET /api/manager/customers/{id}/report` | Manager | Live JSON underwriting & activity report |
| `GET /api/manager/customers/{id}/report/pdf?inline=1` | Manager | Styled A4 PDF report (inline modal or download) |
| `POST /api/manager/customers/{id}/ask` | Manager | Read-only 4-agent analyst query for selected customer |
| `GET /api/manager/pending-approvals` | Manager | Queue with bullet-point rationale & PDF links |
| `GET /api/manager/approvals/{id}/report/pdf?inline=1` | Manager | View/download attached dossier PDF |
| `POST /api/manager/approvals/{id}/approve\|reject\|request-information` | Manager | Authorized decision with audit trail |
| `GET\|POST /api/manager/loan-products` | Manager | List or add dynamic loan products & policy PDFs |
| `PATCH /api/manager/loan-products/{rule_id}/toggle` | Manager | Enable or disable any loan product live |

---

## 14. Security, Privacy & Design Principles

- **Strict Session Isolation:** HttpOnly JWT cookies + backend RBAC (`401` unauthenticated, `403` customer → manager).
- **Zero Cross-Customer Leakage:** Agent 1 blocks cross-customer queries *before* Agent 2 executes SQL.
- **Read-Only Manager Intelligence:** Manager AI queries run with `viewer_role="BANK_MANAGER"` and never trigger loan-taking flows.
- **Deterministic Financial Integrity:** LLM output never overrides eligibility checks, DTI ceilings, EMI math, or approval gates.
- **Masked Identity Data:** Raw Aadhaar and PAN numbers are never stored or logged; test identity documents explicitly report *`identity verification unavailable - test document`*.
- **Full Auditability:** Every registration, profile edit, document upload, loan application, product creation, and manager decision writes to `audit_logs`.
