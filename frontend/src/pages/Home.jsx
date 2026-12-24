import React, { useState } from 'react';
import { useTheme } from '../context/ThemeContext.jsx';
import {
  IconBot, IconChart, IconFile, IconMoon, IconShield, IconSun, IconUsers, IconWallet,
} from '../components/Icons.jsx';

const AGENTS = [
  {
    code: '01',
    name: 'Orchestrator Agent',
    role: 'Intent Routing & Privacy Guard',
    desc: 'Classifies every customer or manager query, enforces strict cross-customer privacy isolation, and dispatches parallel tasks across specialized agents.',
    badge: 'ROUTER',
    responsibilities: [
      'Understand natural-language customer & Bank Manager queries.',
      'Maintain active multi-turn loan application context (pending_workflow).',
      'Enforce strict cross-customer privacy isolation before querying MySQL.',
      'Decide which specialized agents must execute and in what order.',
    ],
    tasks: [
      'Classify intent (loan status, eligibility, available loans, EMI change, payments, documents, chit-chat).',
      'Handle greetings, polite thank-you/goodbye auto-end, and capability questions directly.',
      'Block unauthorized cross-customer requests with the standard privacy refusal.',
      'Dispatch parallel tasks to Agent 2 (MySQL) and Agent 3 (ChromaDB RAG).',
    ],
    inputs: 'Authenticated user message, viewer_role (CUSTOMER | BANK_MANAGER), pending_workflow state',
    outputs: 'Intent classification, execution plan, Agent 2 tasks list, Agent 3 policy query',
    safety: 'Never exposes internal prompts or lets customers access another customer_id.',
  },
  {
    code: '02',
    name: 'Customer & Loan Agent',
    role: 'Live MySQL Financial Investigation',
    desc: 'Executes read-only parameterized SQL queries against customer profiles, employment history, salary credits, credit scores, active loans, and repayments.',
    badge: 'MYSQL',
    responsibilities: [
      'Retrieve accurate, live customer financial records strictly from MySQL 8.0.',
      'Inspect complete repayment histories without double-counting failed attempts.',
      'Investigate credit score history, trend, and external bureau obligations.',
      'Report facts and record references cleanly without making final loan decisions.',
    ],
    tasks: [
      'Query customers, customer_employment, and customer_income_transactions.',
      'Load active loans, loan_applications, repayment_schedule, and overdue installments.',
      'Reconcile loan_payments attempts vs posted loan_transactions & late fees.',
      'Retrieve customer_documents, uploaded_documents, and loan_eligibility_rules.',
    ],
    inputs: 'Authenticated customer_id, requested task categories, optional loan_type filter',
    outputs: 'Structured financial snapshot, masked SQL operation logs, row counts & execution duration',
    safety: 'Strictly read-only parameterized queries scoped exclusively to the authorized customer_id.',
  },
  {
    code: '03',
    name: 'Payment & Policy Agent',
    role: 'ChromaDB RAG & Document Check',
    desc: 'Searches lender policy PDFs using semantic embeddings and validates uploaded KYC/financial documents against mandatory and conditional policy rules.',
    badge: 'RAG',
    responsibilities: [
      'Retrieve exact, verifiable clauses from Personal, Vehicle, and Home Loan policy PDFs.',
      'Distinguish mandatory vs conditional documents and validity requirements.',
      'Validate uploaded customer documents using PyMuPDF/OCR + RAG policy context.',
      'Emit live sub-step progress events (DB open, embed query, vector search, score).',
    ],
    tasks: [
      'Encode policy query using SentenceTransformer (all-MiniLM-L6-v2, 384 dims).',
      'Run cosine similarity search against ChromaDB collection loan_policies.',
      'Map customer_documents & uploaded_documents against policy requirements.',
      'Flag test identity documents explicitly as TEST_ONLY_UNVERIFIED.',
    ],
    inputs: 'Policy search query, loan_type filter, customer & uploaded document metadata',
    outputs: 'Cited policy passages (policy_id, version, page, section), similarity scores & doc findings',
    safety: 'Never invents policy thresholds or treats test identity documents as genuine KYC proof.',
  },
  {
    code: '04',
    name: 'Loan Servicing Agent',
    role: 'Deterministic Decisions & Synthesis',
    desc: 'Combines retrieved data and policy clauses with deterministic underwriting/EMI math to produce grounded, balanced answers and manager dossiers.',
    badge: 'SYNTHESIS',
    responsibilities: [
      'Synthesize Agent 2 financial facts and Agent 3 policy evidence into clear responses.',
      'Enforce strict 12-stage financial pre-screening before requesting documents.',
      'Provide safe EMI increase/decrease recommendations within configured DTI limits.',
      'Route eligible/high-risk requests with detailed PDF dossiers to the Bank Manager.',
    ],
    tasks: [
      'Run deterministic underwriting checks (income, credit trend, age, tenure, DTI, repayment history).',
      'Build interactive UI actions (LOAN_TYPE_SELECTION, DOCUMENT_UPLOAD, LOAN_PROPOSAL, EMI_OPTIONS).',
      'Generate balanced, plain-English responses via local qwen3:8b (no-think mode).',
      'Operate in strict read-only Customer Intelligence mode when used by the Bank Manager.',
    ],
    inputs: 'Combined Agent 2 data, Agent 3 policy passages, user query, deterministic calculations',
    outputs: 'Grounded plain-English response, UI action widget payload, approval dossier metadata',
    safety: 'LLM cannot override deterministic underwriting outcomes or auto-approve loans.',
  },
];

const CAPABILITIES = [
  { icon: <IconShield />, title: 'Strict Pre-Screen Underwriting', desc: 'Evaluates income, credit trend, employment stability, DTI, and repayment history before ever requesting documents.' },
  { icon: <IconFile />, title: 'AI/RAG Document Verification', desc: 'Extracts content from Aadhaar, PAN, salary slips, and bank statements with masked metadata and explicit test-ID notices.' },
  { icon: <IconWallet />, title: 'Smart EMI & Loan Options', desc: 'Calculates exact EMI comparisons, interest savings, and safe increase/decrease recommendations within policy DTI limits.' },
  { icon: <IconChart />, title: 'Executive Manager PDF Dossiers', desc: 'Auto-generates multi-page A4 underwriting PDFs with bullet-point rationale, compliance matrices, and cited policy clauses.' },
  { icon: <IconBot />, title: 'Live Agent Observability', desc: 'Watch every query flow through Agent 1 → parallel Agents 2 & 3 → Agent 4 with 6-tab input, action, output & timing inspectors.' },
  { icon: <IconUsers />, title: 'Role-Based Access Isolation', desc: 'Customers can strictly access only their own data while authorized Bank Managers oversee portfolios and approve requests.' },
];

const MODELS_STACK = [
  {
    id: 'qwen3',
    name: 'qwen3:8b',
    provider: 'Ollama · Local LLM',
    status: 'LIVE',
    short: 'Fast no-think reasoning for chit-chat, intent fallback, document validation, and grounded summaries.',
    role: 'Primary local language model running entirely offline on your machine — zero external API calls.',
    specs: ['Model ID: qwen3:8b (5.2 GB)', 'Mode: No-Think (/no_think, think: false)', 'Context: 4,096 tokens · Warm keep_alive: 30m', 'Typical warm response: ~2.8s'],
    agents: ['Agent 1 (Ambiguous intent fallback)', 'Agent 3 (Document content check)', 'Agent 4 (Plain-English synthesis)'],
    safety: 'Cannot override deterministic eligibility, DTI, EMI, or Bank Manager approval decisions.',
  },
  {
    id: 'minilm',
    name: 'all-MiniLM-L6-v2',
    provider: 'SentenceTransformers',
    status: 'LIVE',
    short: '384-dimensional local semantic embeddings for lightning-fast policy PDF similarity search.',
    role: 'Encodes policy PDF chunks and user queries into dense vectors for accurate ChromaDB retrieval.',
    specs: ['Dimensions: 384-d float vectors', 'Pre-warmed in background thread at startup', 'Offline local inference (CPU-friendly)', 'Sub-second query embedding'],
    agents: ['Agent 3 (Payment & Policy RAG)'],
    safety: 'Strictly read-only retrieval against curated lender policy PDFs.',
  },
  {
    id: 'nomic',
    name: 'nomic-embed-text:latest',
    provider: 'Ollama Embeddings',
    status: 'READY',
    short: 'High-capacity local embedding model installed and available for extended document indexing.',
    role: 'Alternative long-context embedding option already installed in your local Ollama environment.',
    specs: ['Size: 274 MB local model', 'Engine: Ollama local runtime', 'Ready for future large PDF archives'],
    agents: ['Optional upgrade for Agent 3 RAG'],
    safety: '100% local execution — no documents leave your machine.',
  },
  {
    id: 'chromadb',
    name: 'ChromaDB',
    provider: 'Persistent Vector Store',
    status: 'LIVE',
    short: 'Stores indexed Personal, Vehicle, and Home Loan policy PDF chunks with page & clause metadata.',
    role: 'Powers grounded policy citations so every underwriting check and chat answer points to exact PDF clauses.',
    specs: ['Collection: loan_policies', 'Storage: ./vector_store (persistent)', 'Metadata: policy_id, version, page, section'],
    agents: ['Agent 3 (Payment & Policy)', 'Manager PDF Dossier Generator'],
    safety: 'Never invents policy clauses — only cites actual indexed passages.',
  },
  {
    id: 'langgraph',
    name: 'LangGraph StateGraph',
    provider: 'Multi-Agent Orchestrator',
    status: 'LIVE',
    short: 'Coordinates parallel Agent 2 + Agent 3 execution with real-time SSE event streaming.',
    role: 'Manages shared typed state, conditional routing, privacy guards, and live per-stage timing events.',
    specs: ['Pattern: Router → Parallel Fan-Out → Join → Synthesis', 'Transport: Server-Sent Events (SSE)', 'Full 6-tab observability trace'],
    agents: ['Agent 1', 'Agent 2', 'Agent 3', 'Agent 4'],
    safety: 'Enforces backend privacy guard before Agent 2 ever touches MySQL.',
  },
  {
    id: 'pymupdf',
    name: 'PyMuPDF + Tesseract OCR',
    provider: 'Document & PDF Engine',
    status: 'LIVE',
    short: 'Extracts text from uploaded PDFs/images and renders styled multi-page A4 manager PDF dossiers.',
    role: 'Dual engine: reads customer KYC/income uploads and writes formatted banking underwriting reports.',
    specs: ['PyMuPDF (fitz) 1.27 with Story HTML→PDF', 'Tesseract OCR fallback for scanned images', 'Multi-page A4 zebra-striped tables & KPIs'],
    agents: ['Registration KYC check', 'Agent 3 Document check', 'Manager PDF Reports'],
    safety: 'Never stores raw Aadhaar/PAN numbers; test IDs remain explicitly marked.',
  },
  {
    id: 'mysql',
    name: 'MySQL 8.0 + SQLAlchemy',
    provider: 'Relational Banking Store',
    status: 'LIVE',
    short: '27 relational tables holding customers, loans, schedules, payments, transactions, docs & approvals.',
    role: 'Single source of truth for every financial balance, payment attempt, consent record, and audit log.',
    specs: ['Database: loan_servicing_agent (27 tables)', 'Strict parameterized queries via PyMySQL', 'Separate additive auth & approval tables'],
    agents: ['Agent 2 (Read-only)', 'Dashboard APIs', 'Audit & Approval Engine'],
    safety: 'Strict RBAC isolates every customer strictly to their own customer_id.',
  },
  {
    id: 'deterministic',
    name: 'Deterministic Rule Engine',
    provider: 'Python Underwriting Core',
    status: 'LIVE',
    short: 'Exact math for 12-stage underwriting, DTI ratio, credit trends, repayment reconciliation & EMI.',
    role: 'Guarantees reproducible, auditable financial calculations without LLM hallucination.',
    specs: ['12-stage strict pre-screen before doc requests', 'Reconciles EMIs vs attempts (no double count)', 'Exact reducing-balance EMI & savings math'],
    agents: ['Agent 4 (Loan Servicing)', 'Manager Approval Dossiers'],
    safety: 'AI recommendations never auto-approve — Bank Manager holds final authority.',
  },
];

export default function Home({ onSignIn, onSignUp }) {
  const { theme, toggleTheme } = useTheme();
  const [activeModel, setActiveModel] = useState(null);
  const [activeAgent, setActiveAgent] = useState(null);

  return (
    <div className="home-shell">
      {/* Top Navbar */}
      <header className="home-nav">
        <div className="home-nav-inner">
          <div className="home-brand">
            <div className="home-brand-mark"><IconShield style={{ width: 18, height: 18 }} /></div>
            <div>
              <div className="home-brand-name">Sparx</div>
              <div className="home-brand-sub">LOAN SERVICING</div>
            </div>
          </div>

          <nav className="home-links">
            <a href="#agents">4-Agent Architecture</a>
            <a href="#models">AI Models &amp; Stack</a>
            <a href="#capabilities">Capabilities</a>
            <a href="#how-it-works">How It Works</a>
          </nav>

          <div className="home-nav-actions">
            <button className="icon-btn" onClick={toggleTheme} title="Toggle dark/light theme" aria-label="Toggle theme">
              {theme === 'dark' ? <IconSun /> : <IconMoon />}
            </button>
            <button className="btn btn-ghost btn-sm" onClick={onSignIn}>Sign in</button>
            <button className="btn btn-primary btn-sm" onClick={onSignUp}>Create account</button>
          </div>
        </div>
      </header>

      {/* Editorial Hero Section */}
      <section className="home-hero">
        <div className="home-hero-left fade-in">
          <div className="home-eyebrow">AUTONOMOUS LOAN SERVICING</div>
          <h1 className="home-h1">
            Your loan,<br />
            <span className="home-italic">in focus.</span>
          </h1>
          <p className="home-copy">
            Review your balance, explore repayment options, run multi-agent diagnostics, and follow every servicing request with full policy evidence in one place.
          </p>
          <div className="home-cta-row">
            <button className="btn btn-primary" style={{ padding: '12px 22px', fontSize: 14.5 }} onClick={onSignIn}>
              Sign in to workspace
            </button>
            <button className="btn btn-ghost" style={{ padding: '12px 22px', fontSize: 14.5 }} onClick={onSignUp}>
              Create new account
            </button>
          </div>
          <div className="home-status-line">
            <span className="home-live-dot" />
            <span>API: Online · RAG: ChromaDB · Local LLM: qwen3:8b · Deterministic Engine Ready</span>
          </div>
        </div>

        <div className="home-hero-right fade-in">
          <div className="home-showcase">
            <div className="home-showcase-top">
              <span className="home-pill">Team Sparx · LangGraph</span>
              <span className="home-showcase-note">Policy Guardrailed</span>
            </div>

            <div className="mint-card-stack home-card-stack" aria-hidden="true">
              <div className="mint-card-ghost ghost-back" />
              <div className="mint-card-ghost ghost-mid" />
              <div className="mint-card-front">
                <div className="mint-card-title">
                  <strong>Sparx</strong>
                  <span> / Account statement</span>
                </div>
                <svg className="mint-wave" viewBox="0 0 360 72" fill="none">
                  <path d="M8 52 C70 30, 145 48, 225 40 C285 34, 325 30, 352 30" stroke="#0b3a33" strokeWidth="3.2" strokeLinecap="round" />
                  <line x1="8" y1="62" x2="352" y2="62" stroke="#0b3a33" strokeOpacity="0.2" strokeWidth="1.5" />
                </svg>
              </div>
            </div>

            <div className="home-showcase-grid">
              <div className="home-mini-stat">
                <span>DATABASE</span>
                <strong>Live MySQL 8.0</strong>
              </div>
              <div className="home-mini-stat">
                <span>POLICY RAG</span>
                <strong>ChromaDB + PDFs</strong>
              </div>
              <div className="home-mini-stat">
                <span>EXPORTS</span>
                <strong>PDF Dossiers</strong>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* 4-Agent Architecture Section */}
      <section className="home-section" id="agents">
        <div className="home-section-head">
          <div className="home-eyebrow">MULTI-AGENT ORCHESTRATION</div>
          <h2 className="home-h2">Four specialized agents working in concert</h2>
          <p className="home-sub">
            Every request flows cleanly through a transparent LangGraph pipeline with parallel database and policy investigation before a deterministic, grounded answer is delivered.
          </p>
        </div>

        <div className="home-flow-banner">
          <span className="home-flow-chip">Customer Query</span>
          <span className="home-flow-arrow">→</span>
          <span className="home-flow-chip active">01 Orchestrator</span>
          <span className="home-flow-arrow">→</span>
          <span className="home-flow-chip parallel">02 MySQL + 03 RAG (Parallel)</span>
          <span className="home-flow-arrow">→</span>
          <span className="home-flow-chip active">04 Loan Servicing</span>
          <span className="home-flow-arrow">→</span>
          <span className="home-flow-chip">Grounded Response</span>
        </div>

        <div className="home-agent-grid">
          {AGENTS.map((a) => (
            <button
              key={a.code}
              type="button"
              className="home-agent-card"
              onClick={() => setActiveAgent(a)}
              style={{ textAlign: 'left', cursor: 'pointer', color: 'var(--text)', width: '100%' }}
            >
              <div className="home-agent-top">
                <span className="home-agent-num">{a.code}</span>
                <span className="badge COMPLETED">{a.badge}</span>
              </div>
              <h3>{a.name}</h3>
              <div className="home-agent-role">{a.role}</div>
              <p>{a.desc}</p>
              <div className="home-model-cta" style={{ marginTop: 10 }}>Click for responsibilities &amp; tasks →</div>
            </button>
          ))}
        </div>
      </section>

      {/* AI Models & Engine Stack (Hover or Click to Expand Pop-Up) */}
      <section className="home-section" id="models">
        <div className="home-section-head">
          <div className="home-eyebrow">MODELS &amp; ENGINE STACK</div>
          <h2 className="home-h2">Every model powering Sparx</h2>
          <p className="home-sub">
            Click any model card to inspect its expanded architecture, role across the four agents, technical specifications, and security guardrails.
          </p>
        </div>

        <div className="home-model-grid">
          {MODELS_STACK.map((m) => (
            <button
              key={m.id}
              type="button"
              className="home-model-card"
              onClick={() => setActiveModel(m)}
            >
              <div className="home-model-top">
                <span className="home-model-provider">{m.provider}</span>
                <span className={`badge ${m.status === 'LIVE' ? 'COMPLETED' : 'PENDING'}`}>{m.status}</span>
              </div>
              <div className="home-model-name">{m.name}</div>
              <p className="home-model-short">{m.short}</p>
              <div className="home-model-cta">Click to view details →</div>
            </button>
          ))}
        </div>
      </section>

      {/* Capabilities Section */}
      <section className="home-section" id="capabilities">
        <div className="home-section-head">
          <div className="home-eyebrow">PLATFORM CAPABILITIES</div>
          <h2 className="home-h2">Built for clarity, compliance, and speed</h2>
        </div>
        <div className="home-cap-grid">
          {CAPABILITIES.map((c) => (
            <div className="home-cap-card" key={c.title}>
              <div className="home-cap-icon">{c.icon}</div>
              <h3>{c.title}</h3>
              <p>{c.desc}</p>
            </div>
          ))}
        </div>
      </section>

      {/* How It Works */}
      <section className="home-section" id="how-it-works">
        <div className="home-section-head">
          <div className="home-eyebrow">HOW IT WORKS</div>
          <h2 className="home-h2">From question to decision in three steps</h2>
        </div>
        <div className="home-steps-grid">
          <div className="home-step-card">
            <div className="home-step-num">STEP 01</div>
            <h3>Ask in Natural Language</h3>
            <p>Check balances, payment failures, missing documents, EMI options, or start a guided loan application right inside chat.</p>
          </div>
          <div className="home-step-card">
            <div className="home-step-num">STEP 02</div>
            <h3>Parallel Agent Investigation</h3>
            <p>Agent 2 queries live MySQL records while Agent 3 searches policy PDFs in ChromaDB simultaneously with real-time observability.</p>
          </div>
          <div className="home-step-card">
            <div className="home-step-num">STEP 03</div>
            <h3>Verified Output &amp; Manager Control</h3>
            <p>Sensitive requests generate bullet-point underwriting dossiers &amp; styled PDFs routed directly to the Bank Manager for final approval.</p>
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="home-footer">
        <div className="home-footer-inner">
          <span><strong>Sparx Loan Servicing Agent</strong> · Local Demonstration Environment (Synthetic Data)</span>
          <div style={{ display: 'flex', gap: 12 }}>
            <button className="btn btn-ghost btn-sm" onClick={onSignIn}>Sign in</button>
            <button className="btn btn-primary btn-sm" onClick={onSignUp}>Get started</button>
          </div>
        </div>
      </footer>

      {/* Expanded Agent Responsibilities & Tasks Pop-Up */}
      {activeAgent && (
        <div className="modal-backdrop" onClick={() => setActiveAgent(null)}>
          <div
            className="modal-card"
            style={{ maxWidth: 700, width: '94%', maxHeight: '90vh', overflowY: 'auto', padding: 26 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, marginBottom: 14 }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
                  <span className="home-agent-num" style={{ fontSize: 16 }}>AGENT {activeAgent.code}</span>
                  <span className="badge COMPLETED">{activeAgent.badge}</span>
                </div>
                <h3 style={{ fontSize: 23, letterSpacing: '-0.02em' }}>{activeAgent.name}</h3>
                <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--accent)', marginTop: 2 }}>{activeAgent.role}</div>
              </div>
              <button
                type="button"
                className="icon-btn"
                aria-label="Close agent details"
                onClick={() => setActiveAgent(null)}
                style={{ width: 34, height: 34, fontSize: 15, fontWeight: 700 }}
              >
                ✕
              </button>
            </div>

            <p style={{ fontSize: 14, color: 'var(--text-secondary)', lineHeight: 1.55, marginBottom: 14 }}>
              {activeAgent.desc}
            </p>

            <div className="home-popup-grid">
              <div className="home-popup-box">
                <div className="home-popup-label">Core Responsibilities</div>
                <ul>
                  {activeAgent.responsibilities.map((r) => <li key={r}>{r}</li>)}
                </ul>
              </div>
              <div className="home-popup-box">
                <div className="home-popup-label">Specific Tasks Executed</div>
                <ul>
                  {activeAgent.tasks.map((t) => <li key={t}>{t}</li>)}
                </ul>
              </div>
            </div>

            <div className="home-popup-grid" style={{ marginTop: 12 }}>
              <div className="home-popup-box">
                <div className="home-popup-label">Inputs Received</div>
                <p style={{ fontSize: 12.5, color: 'var(--text-secondary)', margin: 0, lineHeight: 1.5 }}>{activeAgent.inputs}</p>
              </div>
              <div className="home-popup-box">
                <div className="home-popup-label">Outputs Produced</div>
                <p style={{ fontSize: 12.5, color: 'var(--text-secondary)', margin: 0, lineHeight: 1.5 }}>{activeAgent.outputs}</p>
              </div>
            </div>

            <div style={{ marginTop: 12, padding: '10px 13px', borderRadius: 10, background: 'var(--accent-soft)', border: '1px solid rgba(20, 184, 166, 0.25)', fontSize: 12.5, color: 'var(--text)' }}>
              <strong>Guardrail &amp; Safety:</strong> {activeAgent.safety}
            </div>
          </div>
        </div>
      )}

      {/* Expanded Model Design Pop-Up */}
      {activeModel && (
        <div className="modal-backdrop" onClick={() => setActiveModel(null)}>
          <div
            className="modal-card"
            style={{ maxWidth: 620, width: '94%', padding: 24 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, marginBottom: 14 }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
                  <span style={{ fontSize: 11, fontWeight: 700, letterSpacing: '0.08em', textTransform: 'uppercase', color: 'var(--accent)' }}>
                    {activeModel.provider}
                  </span>
                  <span className={`badge ${activeModel.status === 'LIVE' ? 'COMPLETED' : 'PENDING'}`}>{activeModel.status}</span>
                </div>
                <h3 style={{ fontSize: 22, letterSpacing: '-0.02em' }}>{activeModel.name}</h3>
              </div>
              <button
                type="button"
                className="icon-btn"
                aria-label="Close model details"
                onClick={() => setActiveModel(null)}
                style={{ width: 34, height: 34, fontSize: 15, fontWeight: 700 }}
              >
                ✕
              </button>
            </div>

            <p style={{ fontSize: 14, color: 'var(--text-secondary)', lineHeight: 1.55, marginBottom: 14 }}>
              {activeModel.role}
            </p>

            <div className="home-popup-grid">
              <div className="home-popup-box">
                <div className="home-popup-label">Technical Specs</div>
                <ul>
                  {activeModel.specs.map((s) => <li key={s}>{s}</li>)}
                </ul>
              </div>
              <div className="home-popup-box">
                <div className="home-popup-label">Powers</div>
                <ul>
                  {activeModel.agents.map((a) => <li key={a}>{a}</li>)}
                </ul>
              </div>
            </div>

            <div style={{ marginTop: 12, padding: '10px 13px', borderRadius: 10, background: 'var(--accent-soft)', border: '1px solid rgba(20, 184, 166, 0.25)', fontSize: 12.5, color: 'var(--text)' }}>
              <strong>Guardrail &amp; Safety:</strong> {activeModel.safety}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
