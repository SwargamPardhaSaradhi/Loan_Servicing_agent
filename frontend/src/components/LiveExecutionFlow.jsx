import React, { useMemo, useState } from 'react';

const AGENT_META = {
  CUSTOMER_QUERY: { badge: 'IN', title: 'Customer Query', role: 'Exact query, request ID & session reference' },
  ORCHESTRATOR: { badge: 'A1', title: 'Agent 1 · Orchestrator', role: 'Intent classification, privacy guard & routing' },
  AGENT_2: { badge: 'A2', title: 'Agent 2 · Customer & Loan', role: 'Read-only MySQL investigation & SQL ops' },
  AGENT_3: { badge: 'A3', title: 'Agent 3 · Payment & Policy', role: 'ChromaDB RAG policy & document search' },
  AGENT_4: { badge: 'A4', title: 'Agent 4 · Loan Servicing', role: 'Deterministic checks, combining & response' },
  FINAL_RESPONSE: { badge: 'OUT', title: 'Final Response', role: 'Verified grounded response & summary' },
};

const NODE_KEYS = Object.keys(AGENT_META);
const INSPECTOR_TABS = ['Overview', 'Input', 'Actions', 'Output', 'Data Transfer', 'Timing'];

function normalizeStatus(raw) {
  if (!raw) return 'WAITING';
  if (raw === 'IN_PROGRESS') return 'PROCESSING';
  if (raw === 'COMPLETED' || raw === 'REQUIRES_INPUT' || raw === 'WAITING_FOR_APPROVAL') return 'COMPLETED';
  if (raw === 'FAILED') return 'FAILED';
  if (raw === 'SKIPPED') return 'SKIPPED';
  return 'WAITING';
}

function fmtTime(ts) {
  if (!ts) return '—';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return String(ts).slice(11, 23);
  return d.toLocaleTimeString('en-GB', { hour12: false }) + '.' + String(d.getMilliseconds()).padStart(3, '0');
}

function sanitize(obj) {
  if (!obj || typeof obj !== 'object') return obj;
  const hidden = new Set(['password', 'password_hash', 'token', 'secret', 'access_token']);
  const out = Array.isArray(obj) ? [] : {};
  for (const [k, v] of Object.entries(obj)) {
    if (hidden.has(k.toLowerCase())) continue;
    out[k] = typeof v === 'object' && v !== null ? sanitize(v) : v;
  }
  return out;
}

function JsonViewer({ data, label }) {
  const [copied, setCopied] = useState(false);
  const str = useMemo(() => JSON.stringify(sanitize(data), null, 2), [data]);
  const copy = () => {
    navigator.clipboard?.writeText(str).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1200);
    }).catch(() => {});
  };
  return (
    <div style={{ marginTop: 6 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
        <span className="orch-detail-label" style={{ marginBottom: 0 }}>{label}</span>
        <button type="button" className="btn btn-ghost btn-sm" style={{ padding: '2px 8px', fontSize: 11 }} onClick={copy}>
          {copied ? 'Copied!' : 'Copy JSON'}
        </button>
      </div>
      <pre className="code-box" style={{ marginTop: 0, maxHeight: 240 }}>{str}</pre>
    </div>
  );
}

function Connector({ state, variant = 'straight' }) {
  const cls = `orch-conn-path ${state === 'PROCESSING' ? 'is-active' : state === 'COMPLETED' ? 'is-done' : state === 'FAILED' ? 'is-fail' : ''}`;
  if (variant === 'fork') {
    return (
      <svg className="orch-svg-fork" viewBox="0 0 44 156" preserveAspectRatio="none" aria-hidden="true">
        <path className={cls} d="M0,78 C20,78 20,34 40,34" />
        <path className={cls} d="M0,78 C20,78 20,122 40,122" />
        <polygon className="orch-arrow" points="44,34 36,30 36,38" />
        <polygon className="orch-arrow" points="44,122 36,118 36,126" />
      </svg>
    );
  }
  if (variant === 'merge') {
    return (
      <svg className="orch-svg-fork" viewBox="0 0 44 156" preserveAspectRatio="none" aria-hidden="true">
        <path className={cls} d="M0,34 C22,34 22,78 40,78" />
        <path className={cls} d="M0,122 C22,122 22,78 40,78" />
        <polygon className="orch-arrow" points="44,78 36,74 36,82" />
      </svg>
    );
  }
  return (
    <svg className="orch-svg-line" viewBox="0 0 32 24" preserveAspectRatio="none" aria-hidden="true">
      <line className={cls} x1="0" y1="12" x2="26" y2="12" />
      <polygon className="orch-arrow" points="32,12 24,8 24,16" />
    </svg>
  );
}

const AgentNode = React.memo(function AgentNode({ nodeKey, data, selected, onSelect }) {
  const meta = AGENT_META[nodeKey];
  const st = data?.status || 'WAITING';
  const ms = data?.payload?.duration_ms ?? data?.payload?.total_execution_ms ?? null;

  return (
    <button
      type="button"
      className={`orch-card status-${st.toLowerCase()} ${selected ? 'is-selected' : ''}`}
      onClick={() => onSelect(nodeKey)}
    >
      <div className="orch-card-top">
        <span className="orch-badge">{meta.badge}</span>
        <span className={`orch-status-pill pill-${st.toLowerCase()}`}>
          <span className="orch-dot" />
          {st}
        </span>
      </div>
      <div className="orch-card-title">{meta.title}</div>
      <div className="orch-card-role">{meta.role}</div>
      <div className="orch-card-foot">
        <span>{ms !== null ? `${ms} ms` : fmtTime(data?.timestamp)}</span>
        <span className="orch-inspect-hint">{selected ? 'Open' : 'Inspect'}</span>
      </div>
    </button>
  );
});

export default function LiveExecutionFlow({ events = [], activeRequestId, history = [], onSelectHistory }) {
  const [selectedKey, setSelectedKey] = useState(null);
  const [tab, setTab] = useState('Overview');

  const { nodeStates, transfers, totalMs, overallStatus, activeLabel, executedAgents, skippedAgents } = useMemo(() => {
    const map = {};
    NODE_KEYS.forEach((k) => {
      map[k] = { status: 'WAITING', payload: {}, timestamp: null, startTs: null };
    });

    const trs = [];
    let selectedAgents = null;
    let ms = null;

    for (const ev of events) {
      if (ev.event_type === 'DATA_TRANSFER') {
        trs.push(ev);
        continue;
      }
      if (ev.event_type === 'ERROR') {
        map.AGENT_4 = { status: 'FAILED', payload: ev.payload || {}, timestamp: ev.timestamp, startTs: map.AGENT_4.startTs };
        continue;
      }
      if (map[ev.event_type]) {
        const nextStatus = normalizeStatus(ev.status);
        const prev = map[ev.event_type];
        map[ev.event_type] = {
          status: nextStatus,
          payload: { ...(prev.payload || {}), ...(ev.payload || {}) },
          timestamp: ev.timestamp,
          startTs: prev.startTs || ev.timestamp,
        };
        if (ev.event_type === 'ORCHESTRATOR' && Array.isArray(ev.payload?.agents_selected)) {
          selectedAgents = new Set(ev.payload.agents_selected);
        }
        if (ev.event_type === 'FINAL_RESPONSE' && ev.payload?.total_execution_ms != null) {
          ms = ev.payload.total_execution_ms;
        }
      }
    }

    if (selectedAgents) {
      if (!selectedAgents.has('AGENT_2') && map.AGENT_2.status === 'WAITING') map.AGENT_2.status = 'SKIPPED';
      if (!selectedAgents.has('AGENT_3') && map.AGENT_3.status === 'WAITING') map.AGENT_3.status = 'SKIPPED';
      if (!selectedAgents.has('AGENT_4') && map.AGENT_4.status === 'WAITING') map.AGENT_4.status = 'SKIPPED';
    }

    const statuses = NODE_KEYS.map((k) => map[k].status);
    let overall = 'WAITING';
    if (statuses.includes('FAILED')) overall = 'FAILED';
    else if (statuses.includes('PROCESSING')) overall = 'PROCESSING';
    else if (map.FINAL_RESPONSE.status === 'COMPLETED') overall = 'COMPLETED';

    const processingNode = NODE_KEYS.find((k) => map[k].status === 'PROCESSING');
    const activeLbl = processingNode
      ? AGENT_META[processingNode].title
      : overall === 'COMPLETED'
      ? 'Completed'
      : 'Standby';

    const execList = ['ORCHESTRATOR', 'AGENT_2', 'AGENT_3', 'AGENT_4'].filter((k) => map[k].status === 'COMPLETED');
    const skipList = ['ORCHESTRATOR', 'AGENT_2', 'AGENT_3', 'AGENT_4'].filter((k) => map[k].status === 'SKIPPED');

    return {
      nodeStates: map,
      transfers: trs,
      totalMs: ms,
      overallStatus: overall,
      activeLabel: activeLbl,
      executedAgents: execList,
      skippedAgents: skipList,
    };
  }, [events]);

  const maxTransferMs = useMemo(() => Math.max(1, ...transfers.map((t) => Number(t.payload?.duration_ms || 0))), [transfers]);

  const branchState = (nodeStates.AGENT_2.status === 'PROCESSING' || nodeStates.AGENT_3.status === 'PROCESSING')
    ? 'PROCESSING'
    : (nodeStates.AGENT_2.status === 'FAILED' || nodeStates.AGENT_3.status === 'FAILED')
    ? 'FAILED'
    : (nodeStates.AGENT_2.status === 'COMPLETED' || nodeStates.AGENT_3.status === 'COMPLETED')
    ? 'COMPLETED'
    : 'WAITING';

  const handleSelect = (k) => {
    setSelectedKey((prev) => (prev === k ? null : k));
    setTab('Overview');
  };

  const selectedNode = selectedKey ? nodeStates[selectedKey] : null;
  const selectedMeta = selectedKey ? AGENT_META[selectedKey] : null;

  const getInputObj = (k, p) => {
    if (k === 'CUSTOMER_QUERY') return { query: p.query, customer_id: p.customer_id, request_id: p.request_id };
    if (k === 'ORCHESTRATOR') return { received_query: p.received_query, customer_id: p.customer_id };
    if (k === 'AGENT_2') return { requested_tasks: p.requested_tasks, task_id: p.task_id };
    if (k === 'AGENT_3') return { policy_query: p.policy_query, loan_type_filter: p.loan_type_filter, task_id: p.task_id };
    if (k === 'AGENT_4') return { intent: p.intent, combined_from: ['AGENT_2', 'AGENT_3'] };
    return { final_status: overallStatus, agents_involved: p.agents_involved };
  };

  const getOutputObj = (k, p) => {
    if (k === 'ORCHESTRATOR') return { intent: p.identified_intent, agents_selected: p.agents_selected, tasks_for_agent_2: p.tasks_for_agent_2, policy_query_for_agent_3: p.policy_query_for_agent_3 };
    if (k === 'AGENT_2') return { tables_accessed: p.tables_accessed, data_keys: p.data_keys, retrieved_summary: p.retrieved_summary };
    if (k === 'AGENT_3') return { retrieval_status: p.retrieval_status, policies_accessed: p.policies_accessed, passages_count: p.passages?.length || 0, doc_findings: p.document_verification_findings };
    if (k === 'AGENT_4') return { ui_action: p.ui_action, requires_manager_approval: p.requires_manager_approval, calculations: p.calculations };
    if (k === 'FINAL_RESPONSE') return { ui_action: p.ui_action, total_execution_ms: p.total_execution_ms, response_preview: (p.response || '').slice(0, 320) };
    return p;
  };

  return (
    <section className="orch-shell" aria-label="Live Multi-Agent Observability Pipeline">
      {/* Header Metadata */}
      <div className="orch-header">
        <div>
          <div className="orch-title">Live Multi-Agent Pipeline &amp; Observability</div>
          <div className="orch-meta">
            <span>Request: <code>{activeRequestId || '—'}</code></span>
            <span className="orch-sep">·</span>
            <span>Total: <strong>{totalMs != null ? `${totalMs} ms` : '—'}</strong></span>
            <span className="orch-sep">·</span>
            <span>Active: <strong>{activeLabel}</strong></span>
            <span className="orch-sep">·</span>
            <span>Executed: <strong>{executedAgents.length}</strong>{skippedAgents.length > 0 ? ` · Skipped: ${skippedAgents.length}` : ''}</span>
          </div>
        </div>
        <span className={`orch-status-pill pill-${overallStatus.toLowerCase()}`}>
          <span className="orch-dot" />
          {overallStatus}
        </span>
      </div>

      {/* Horizontal 5-Column Parallel Pipeline */}
      <div className="orch-track">
        <AgentNode nodeKey="CUSTOMER_QUERY" data={nodeStates.CUSTOMER_QUERY} selected={selectedKey === 'CUSTOMER_QUERY'} onSelect={handleSelect} />
        <Connector state={nodeStates.ORCHESTRATOR.status} />
        <AgentNode nodeKey="ORCHESTRATOR" data={nodeStates.ORCHESTRATOR} selected={selectedKey === 'ORCHESTRATOR'} onSelect={handleSelect} />
        <Connector variant="fork" state={branchState} />

        <div className="orch-parallel">
          <AgentNode nodeKey="AGENT_2" data={nodeStates.AGENT_2} selected={selectedKey === 'AGENT_2'} onSelect={handleSelect} />
          <AgentNode nodeKey="AGENT_3" data={nodeStates.AGENT_3} selected={selectedKey === 'AGENT_3'} onSelect={handleSelect} />
        </div>

        <Connector variant="merge" state={nodeStates.AGENT_4.status} />
        <AgentNode nodeKey="AGENT_4" data={nodeStates.AGENT_4} selected={selectedKey === 'AGENT_4'} onSelect={handleSelect} />
        <Connector state={nodeStates.FINAL_RESPONSE.status} />
        <AgentNode nodeKey="FINAL_RESPONSE" data={nodeStates.FINAL_RESPONSE} selected={selectedKey === 'FINAL_RESPONSE'} onSelect={handleSelect} />
      </div>

      {/* Parallel Execution Paths & Timing Strip */}
      {transfers.length > 0 && (
        <div className="orch-paths">
          {transfers.map((tr) => {
            const dur = Number(tr.payload?.duration_ms || 0);
            const pct = Math.max(6, Math.round((dur / maxTransferMs) * 100));
            return (
              <div className="orch-path-row" key={tr.event_id}>
                <span className="orch-path-label">⇄ {tr.title}</span>
                <div className="orch-path-bar-track">
                  <div className="orch-path-bar-fill" style={{ width: `${pct}%` }} />
                </div>
                <span className="orch-path-ms">{dur} ms</span>
              </div>
            );
          })}
        </div>
      )}

      {/* 6-Tab Expandable Agent Inspector */}
      {selectedKey && selectedNode && selectedMeta && (
        <div className="orch-inspector">
          <div className="orch-inspector-head">
            <div>
              <strong>{selectedMeta.title}</strong>
              <span className="orch-inspector-role"> — {selectedMeta.role}</span>
            </div>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSelectedKey(null)}>Close</button>
          </div>

          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 12 }}>
            {INSPECTOR_TABS.map((t) => (
              <button
                key={t}
                type="button"
                className={`btn btn-sm ${tab === t ? 'btn-primary' : 'btn-ghost'}`}
                onClick={() => setTab(t)}
              >
                {t}
              </button>
            ))}
          </div>

          {tab === 'Overview' && (
            <>
              <div className="orch-inspector-grid">
                <div className="orch-kv"><span>Status</span><strong className={`status-text-${selectedNode.status.toLowerCase()}`}>{selectedNode.status}</strong></div>
                <div className="orch-kv"><span>Duration</span><strong>{selectedNode.payload?.duration_ms ?? selectedNode.payload?.total_execution_ms ?? '—'} ms</strong></div>
                {selectedNode.payload?.identified_intent && <div className="orch-kv"><span>Intent</span><code>{selectedNode.payload.identified_intent}</code></div>}
                {selectedNode.payload?.task_id && <div className="orch-kv"><span>Task ID</span><code>{selectedNode.payload.task_id}</code></div>}
              </div>
              {selectedNode.payload?.current_activity && (
                <div className="orch-detail-block">
                  <div className="orch-detail-label">Current Activity</div>
                  <div>{selectedNode.payload.current_activity}</div>
                </div>
              )}
              {Array.isArray(selectedNode.payload?.execution_plan) && (
                <div className="orch-detail-block">
                  <div className="orch-detail-label">Routing Rationale</div>
                  <ul className="orch-list">
                    {selectedNode.payload.execution_plan.map((s, i) => <li key={i}>{s}</li>)}
                  </ul>
                </div>
              )}
            </>
          )}

          {tab === 'Input' && <JsonViewer label="Sanitized Input Received" data={getInputObj(selectedKey, selectedNode.payload)} />}

          {tab === 'Actions' && (
            <div className="orch-detail-block" style={{ marginTop: 0 }}>
              {Array.isArray(selectedNode.payload?.sub_steps) && selectedNode.payload.sub_steps.length > 0 && (
                <div style={{ marginBottom: 10 }}>
                  <div className="orch-detail-label">Live Stage Breakdown</div>
                  <div className="sub-steps-list">
                    {selectedNode.payload.sub_steps.map((s, i) => (
                      <div className="sub-step-row" key={`${s.label}-${i}`}>
                        <span><strong>{s.label}:</strong> {s.detail}</span>
                        <code>{s.ms != null ? `${s.ms} ms` : '…'}</code>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {Array.isArray(selectedNode.payload?.queries_executed) && selectedNode.payload.queries_executed.length > 0 && (
                <div style={{ marginBottom: 10 }}>
                  <div className="orch-detail-label">Sanitized SQL Operations ({selectedNode.payload.queries_executed.length})</div>
                  <div className="code-box">
                    {selectedNode.payload.queries_executed.map((q) => (
                      `${q.sql}\n  → rows: ${q.row_count} (${q.duration_ms} ms)`
                    )).join('\n\n')}
                  </div>
                </div>
              )}
              {Array.isArray(selectedNode.payload?.passages) && selectedNode.payload.passages.length > 0 && (
                <div>
                  <div className="orch-detail-label">ChromaDB Policy Passages ({selectedNode.payload.passages.length})</div>
                  <div className="code-box">
                    {selectedNode.payload.passages.map((p) => (
                      `${p.policy_id} v${p.version} p.${p.page_number} (${p.section}): ${(p.text || '').slice(0, 220)}…`
                    )).join('\n\n')}
                  </div>
                </div>
              )}
              {!selectedNode.payload?.sub_steps?.length && !selectedNode.payload?.queries_executed?.length && !selectedNode.payload?.passages?.length && (
                <p style={{ color: 'var(--muted)' }}>No tool/database sub-operations recorded for this node.</p>
              )}
            </div>
          )}

          {tab === 'Output' && <JsonViewer label="Structured Output Generated" data={getOutputObj(selectedKey, selectedNode.payload)} />}

          {tab === 'Data Transfer' && (
            <div className="orch-detail-block" style={{ marginTop: 0 }}>
              {transfers.length === 0 ? (
                <p style={{ color: 'var(--muted)' }}>No inter-agent data transfers recorded yet.</p>
              ) : transfers.map((tr) => (
                <div key={tr.event_id} style={{ marginBottom: 10 }}>
                  <JsonViewer label={`${tr.title} (${tr.payload?.duration_ms ?? 0} ms)`} data={tr.payload?.final_data_sent || tr.payload} />
                </div>
              ))}
            </div>
          )}

          {tab === 'Timing' && (
            <div className="orch-inspector-grid">
              <div className="orch-kv"><span>Start Time</span><span>{fmtTime(selectedNode.startTs)}</span></div>
              <div className="orch-kv"><span>Completion Time</span><span>{fmtTime(selectedNode.timestamp)}</span></div>
              <div className="orch-kv"><span>Execution Duration</span><strong>{selectedNode.payload?.duration_ms ?? selectedNode.payload?.total_execution_ms ?? '—'} ms</strong></div>
              <div className="orch-kv"><span>Total Request Time</span><strong>{totalMs ?? '—'} ms</strong></div>
            </div>
          )}
        </div>
      )}

      {/* Session Execution History (lazy selector) */}
      {history.length > 1 && onSelectHistory && (
        <div style={{ marginTop: 12, paddingTop: 10, borderTop: '1px solid var(--border-subtle)', display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
          <span style={{ fontSize: 11.5, color: 'var(--muted)', fontWeight: 600 }}>Execution History:</span>
          {history.slice(0, 8).map((h) => (
            <button
              key={h.request_id}
              type="button"
              className={`chip-btn ${h.request_id === activeRequestId ? 'active' : ''}`}
              onClick={() => onSelectHistory(h)}
              title={h.query}
            >
              {h.request_id} ({h.total_ms ?? '—'} ms)
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
