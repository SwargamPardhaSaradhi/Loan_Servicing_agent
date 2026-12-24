import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend,
  Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';
import { useAuth } from '../context/AuthContext.jsx';
import { useTheme } from '../context/ThemeContext.jsx';
import { apiFetch, streamChatMessage } from '../services/api';
import { DynamicWidget } from '../components/DynamicWidgets.jsx';
import LiveExecutionFlow from '../components/LiveExecutionFlow.jsx';
import MessageText from '../components/MessageText.jsx';
import {
  IconBell, IconBot, IconChart, IconDownload, IconEye, IconFile, IconLogout,
  IconMoon, IconPlus, IconSend, IconShield, IconSun, IconTrash, IconUpload, IconUser, IconWallet,
} from '../components/Icons.jsx';

const inr = (v) => `₹${Number(v || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
const COLORS = ['#0f766e', '#10b981', '#d97706', '#dc2626', '#155e75'];

export default function CustomerPortal() {
  const { user, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const [page, setPage] = useState('overview'); // overview | loans | transactions | documents | reports | assistant | profile
  const [sidebarCollapsed, setSidebarCollapsed] = useState(true);
  const [profileMenuOpen, setProfileMenuOpen] = useState(false);

  const [summary, setSummary] = useState(null);
  const [docs, setDocs] = useState({ existing_documents: [], uploaded_documents: [] });
  const [servicingReqs, setServicingReqs] = useState([]);
  const [loading, setLoading] = useState(true);

  // Filters & modals
  const [txSearch, setTxSearch] = useState('');
  const [txStatusFilter, setTxStatusFilter] = useState('ALL');
  const [docPreview, setDocPreview] = useState(null);
  const [uploadType, setUploadType] = useState('BANK_STATEMENT');
  const [uploadFile, setUploadFile] = useState(null);
  const [uploadPct, setUploadPct] = useState(0);
  const [uploadMsg, setUploadMsg] = useState('');
  const [curPwd, setCurPwd] = useState('');
  const [newPwd, setNewPwd] = useState('');
  const [pwdMsg, setPwdMsg] = useState('');
  const [editForm, setEditForm] = useState({ phone_number: '', email: '', address: '', city: '', state: '', postal_code: '' });
  const [editMsg, setEditMsg] = useState('');
  const [editSaving, setEditSaving] = useState(false);

  // AI Chatbot + Execution History
  const makeWelcome = () => ({
    id: `w-${Date.now()}`,
    sender_type: 'AGENT',
    message: `Welcome back, **${user.display_name}**! Ask about your loans, EMI schedule, payment history, documents, or apply for a new loan.`,
    ui_action: 'TEXT',
    data: {},
    timestamp: new Date().toLocaleTimeString('en-GB', { hour12: false }),
  });
  const [messages, setMessages] = useState([makeWelcome()]);
  const [input, setInput] = useState('');
  const [conversationId, setConversationId] = useState(null);
  const [sending, setSending] = useState(false);
  const [convEnded, setConvEnded] = useState(false);
  const [activeStage, setActiveStage] = useState('');
  const [events, setEvents] = useState([]);
  const [activeRequestId, setActiveRequestId] = useState(null);
  const [execHistory, setExecHistory] = useState([]);
  const endRef = useRef(null);
  const chatScrollRef = useRef(null);

  const loadData = async () => {
    setLoading(true);
    try {
      const [sRes, dRes, srRes] = await Promise.all([
        apiFetch('/api/dashboard/summary'),
        apiFetch('/api/documents'),
        apiFetch('/api/servicing-requests').catch(() => ({ servicing_requests: [] })),
      ]);
      setSummary(sRes);
      setDocs(dRes);
      setServicingReqs(srRes.servicing_requests || []);
      if (sRes?.profile) {
        setEditForm({
          phone_number: sRes.profile.phone_number || '',
          email: sRes.profile.email || '',
          address: sRes.profile.address || '',
          city: sRes.profile.city || '',
          state: sRes.profile.state || '',
          postal_code: sRes.profile.postal_code || '',
        });
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { loadData(); }, []);
  useEffect(() => {
    if (chatScrollRef.current) {
      chatScrollRef.current.scrollTop = chatScrollRef.current.scrollHeight;
    }
  }, [messages, sending]);

  const sendMessage = async (text, extra = {}) => {
    const clean = (text || '').trim();
    if (!clean || sending) return;
    if (convEnded) setConvEnded(false);
    setSending(true);
    setActiveStage('Agent 1 understanding your query…');
    const collected = [];
    let reqId = null;
    setEvents([]);
    setMessages((prev) => [
      ...prev,
      { id: `u-${Date.now()}`, sender_type: 'CUSTOMER', message: clean, ui_action: 'TEXT', timestamp: new Date().toLocaleTimeString('en-GB', { hour12: false }) },
    ]);
    setInput('');

    await streamChatMessage(
      { message: clean, conversation_id: conversationId, ...extra },
      {
        onMeta: (m) => {
          reqId = m.request_id;
          setConversationId(m.conversation_id);
          setActiveRequestId(m.request_id);
        },
        onStep: (ev) => {
          collected.push(ev);
          setEvents([...collected]);
          if (ev.agent === 'Agent 2') setActiveStage('Agent 2 retrieving MySQL loan & account records…');
          else if (ev.agent === 'Agent 3') setActiveStage('Agent 3 searching ChromaDB policies & documents…');
          else if (ev.agent === 'Agent 4') setActiveStage('Agent 4 combining results & preparing answer…');
        },
        onDone: (res) => {
          setMessages((prev) => [
            ...prev,
            {
              id: `a-${Date.now()}`,
              sender_type: 'AGENT',
              message: res.message,
              ui_action: res.ui_action || 'TEXT',
              data: res.data || {},
              request_id: reqId,
              timestamp: new Date().toLocaleTimeString('en-GB', { hour12: false }),
            },
          ]);
          const finalEv = collected.find((e) => e.event_type === 'FINAL_RESPONSE');
          if (reqId) {
            setExecHistory((prev) => [
              { request_id: reqId, query: clean, events: [...collected], total_ms: finalEv?.payload?.total_execution_ms ?? null },
              ...prev.slice(0, 14),
            ]);
          }
          if (res.ui_action === 'CONVERSATION_ENDED' || res.data?.conversation_ended) setConvEnded(true);
          setActiveStage('');
          setSending(false);
          loadData();
        },
        onError: (err) => {
          setMessages((prev) => [...prev, { id: `e-${Date.now()}`, sender_type: 'AGENT', message: `Error: ${err.message}`, ui_action: 'ERROR' }]);
          setActiveStage('');
          setSending(false);
        },
      }
    );
  };

  const startNewChat = async () => {
    if (conversationId) {
      await apiFetch(`/api/chat/end-conversation?conversation_id=${conversationId}`, { method: 'POST' }).catch(() => {});
    }
    setConversationId(null);
    setConvEnded(false);
    setEvents([]);
    setActiveRequestId(null);
    setMessages([makeWelcome()]);
  };

  const handleUploadDoc = async (e) => {
    e.preventDefault();
    if (!uploadFile) return;
    setUploadMsg('');
    setUploadPct(35);
    const fd = new FormData();
    fd.append('file', uploadFile);
    fd.append('document_type', uploadType);
    try {
      setUploadPct(70);
      const resp = await fetch('/api/documents/upload', { method: 'POST', credentials: 'include', body: fd });
      const data = await resp.json();
      setUploadPct(100);
      if (!resp.ok) throw new Error(data.detail || 'Upload failed');
      setUploadMsg(`${data.verification_status === 'AVAILABLE_AND_VERIFIED' ? '✓ Verified' : 'Uploaded'}: ${data.verification_notes || uploadFile.name}`);
      setUploadFile(null);
      loadData();
    } catch (err) {
      setUploadPct(0);
      setUploadMsg(`Error: ${err.message}`);
    }
  };

  const handleSaveProfile = async (e) => {
    e.preventDefault();
    setEditMsg('');
    setEditSaving(true);
    try {
      const res = await apiFetch('/api/dashboard/profile', {
        method: 'PATCH',
        body: JSON.stringify(editForm),
      });
      setEditMsg(res.message);
      loadData();
    } catch (err) {
      setEditMsg(`Error: ${err.message}`);
    } finally {
      setEditSaving(false);
    }
  };

  const handleChangePassword = async (e) => {
    e.preventDefault();
    setPwdMsg('');
    try {
      const res = await apiFetch('/api/auth/change-password', {
        method: 'POST',
        body: JSON.stringify({ current_password: curPwd, new_password: newPwd }),
      });
      setPwdMsg(res.message);
      setCurPwd('');
      setNewPwd('');
    } catch (err) {
      setPwdMsg(`Error: ${err.message}`);
    }
  };

  // Derived real chart datasets from MySQL
  const kpis = summary?.kpis || {};
  const totalRepaid = Math.max(0, Number(kpis.total_loan_amount || 0) - Number(kpis.total_outstanding || 0));
  const unreadCount = (summary?.notifications || []).filter((n) => !n.is_read).length;
  const initials = (user.display_name || 'C').split(' ').map((w) => w[0]).slice(0, 2).join('').toUpperCase();

  const monthlyPaymentsData = useMemo(() => {
    const map = {};
    (summary?.payments || []).forEach((p) => {
      const ym = (p.payment_date || '').slice(0, 7);
      if (!ym) return;
      map[ym] = map[ym] || { month: ym, paid: 0, failed: 0 };
      if (p.payment_status === 'SUCCESS') map[ym].paid += Number(p.payment_amount || 0);
      else if (p.payment_status === 'FAILED') map[ym].failed += Number(p.payment_amount || 0);
    });
    return Object.values(map).sort((a, b) => a.month.localeCompare(b.month));
  }, [summary]);

  const piData = useMemo(() => {
    return (summary?.schedule || []).slice(0, 12).map((s) => ({
      name: `#${s.installment_number}`,
      principal: Number(s.principal_due || 0),
      interest: Number(s.interest_due || 0),
    }));
  }, [summary]);

  const balanceDonut = useMemo(() => ([
    { name: 'Repaid', value: Math.max(0, Math.round(totalRepaid)) },
    { name: 'Outstanding', value: Math.max(0, Math.round(kpis.total_outstanding || 0)) },
  ]), [totalRepaid, kpis.total_outstanding]);

  const filteredPayments = useMemo(() => {
    const q = txSearch.trim().toLowerCase();
    return (summary?.payments || []).filter((p) => {
      if (txStatusFilter !== 'ALL' && p.payment_status !== txStatusFilter) return false;
      if (!q) return true;
      return `${p.payment_id} ${p.payment_reference} ${p.payment_method} ${p.loan_id}`.toLowerCase().includes(q);
    });
  }, [summary, txSearch, txStatusFilter]);

  const totalPrincipalRepaid = useMemo(() => (summary?.schedule || []).filter((s) => s.payment_status === 'PAID').reduce((acc, s) => acc + Number(s.principal_due || 0), 0), [summary]);
  const totalInterestPaid = useMemo(() => (summary?.schedule || []).filter((s) => s.payment_status === 'PAID').reduce((acc, s) => acc + Number(s.interest_due || 0), 0), [summary]);

  const navItems = [
    { id: 'overview', label: 'Overview Dashboard', icon: <IconChart /> },
    { id: 'assistant', label: 'AI Assistant', icon: <IconBot /> },
    { id: 'loans', label: 'My Loans & Details', icon: <IconWallet />, badge: kpis.active_loans_count || null },
    { id: 'transactions', label: 'Transactions & EMI', icon: <IconBell /> },
    { id: 'documents', label: 'My Documents', icon: <IconFile />, badge: kpis.documents_count || null },
    { id: 'reports', label: 'Applications & Reports', icon: <IconShield /> },
  ];

  const pageMeta = {
    overview: { title: 'Overview Dashboard', sub: `Welcome back, ${user.display_name} · Live financial snapshot` },
    loans: { title: 'My Loans & Details', sub: 'Active accounts, P&I breakdown & servicing options' },
    transactions: { title: 'Transactions & EMI Schedule', sub: 'Payment history, filters & upcoming installments' },
    documents: { title: 'My Documents', sub: 'Identity verification status, previews & uploads' },
    reports: { title: 'Applications, Requests & Reports', sub: 'Track applications & 6-month repayment insights' },
    assistant: { title: 'AI Assistant', sub: 'Live 4-agent loan servicing chatbot & workflow pipeline' },
    profile: { title: 'Profile', sub: 'Your personal information, employment, credit summary & alerts' },
    settings: { title: 'Settings', sub: 'Theme preferences, account security & password management' },
  };

  return (
    <div className={`portal-shell ${sidebarCollapsed ? 'is-collapsed' : ''}`}>
      <aside className="sidebar">
        <div className="sidebar-top-row">
          {!sidebarCollapsed && (
            <div className="sidebar-brand">
              <div className="mark"><IconShield /></div>
              <span className="sidebar-brand-text">Sparx Loan AI</span>
            </div>
          )}
          <button
            type="button"
            className="sidebar-collapse-btn"
            onClick={() => setSidebarCollapsed((v) => !v)}
            title={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {sidebarCollapsed ? '☰' : '‹'}
          </button>
        </div>
        <nav className="sidebar-nav">
          {navItems.map((n) => (
            <button key={n.id} title={n.label} className={`nav-item ${page === n.id ? 'active' : ''}`} onClick={() => setPage(n.id)}>
              {n.icon}<span className="nav-label">{n.label}</span>
              {n.badge ? <span className="nav-badge">{n.badge}</span> : null}
            </button>
          ))}
        </nav>
        <div className="sidebar-footer">
          <button className="btn btn-ghost btn-sm" title="Logout" onClick={logout} style={{ width: '100%' }}><IconLogout /><span>Logout</span></button>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div>
            <div className="topbar-title">{pageMeta[page].title}</div>
            <div className="topbar-sub">{pageMeta[page].sub}</div>
          </div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <button className="btn btn-primary btn-sm" onClick={() => setPage('assistant')}><IconBot /><span>Ask AI</span></button>
            <div className="profile-menu-wrap">
              <button type="button" className="profile-avatar-btn" onClick={() => setProfileMenuOpen((v) => !v)} title={user.display_name}>
                <span className="profile-avatar-circle">{initials}</span>
                <span style={{ fontSize: 12.5, fontWeight: 700 }}>{user.display_name.split(' ')[0]}</span>
              </button>
              {profileMenuOpen && (
                <div className="profile-dropdown">
                  <div className="profile-dropdown-head">
                    <div style={{ fontWeight: 700, fontSize: 13.5 }}>{user.display_name}</div>
                    <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>{user.customer_id} · Customer</div>
                  </div>
                  <button type="button" className="profile-dropdown-item" onClick={() => { setPage('profile'); setProfileMenuOpen(false); }}>
                    <IconUser /><span>Profile</span>
                  </button>
                  <button type="button" className="profile-dropdown-item" onClick={() => { setPage('settings'); setProfileMenuOpen(false); }}>
                    <IconShield /><span>Settings</span>
                  </button>
                  <button type="button" className="profile-dropdown-item" onClick={() => { toggleTheme(); }}>
                    {theme === 'dark' ? <IconSun /> : <IconMoon />}
                    <span>Switch to {theme === 'dark' ? 'Light Mode' : 'Dark Mode'}</span>
                  </button>
                  <div style={{ borderTop: '1px solid var(--border-subtle)', margin: '6px 0' }} />
                  <button type="button" className="profile-dropdown-item danger" onClick={logout}>
                    <IconLogout /><span>Logout</span>
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        <div className="content fade-in" key={page}>
          {/* === PAGE 1: OVERVIEW DASHBOARD === */}
          {page === 'overview' && (
            <>
              {loading ? (
                <div className="kpi-grid">{[1, 2, 3, 4].map((i) => <div key={i} className="skeleton" style={{ height: 98 }} />)}</div>
              ) : (
                <div className="kpi-grid">
                  <div className="kpi-card">
                    <div className="kpi-label"><span>Sanctioned Loan</span><span className={`badge ${kpis.payment_status}`}>{kpis.payment_status?.replace(/_/g, ' ')}</span></div>
                    <div className="kpi-value">{inr(kpis.total_loan_amount)}</div>
                    <div className="kpi-foot">{kpis.active_loans_count || 0} active loan(s)</div>
                  </div>
                  <div className="kpi-card">
                    <div className="kpi-label"><span>Outstanding Balance</span><span>{kpis.repaid_pct || 0}% repaid</span></div>
                    <div className="kpi-value">{inr(kpis.total_outstanding)}</div>
                    <div className="progress-track" style={{ marginTop: 8 }}><div className="progress-fill" style={{ width: `${kpis.repaid_pct || 0}%` }} /></div>
                  </div>
                  <div className="kpi-card">
                    <div className="kpi-label"><span>Total Repaid</span><span className="badge COMPLETED">PAID</span></div>
                    <div className="kpi-value">{inr(totalRepaid)}</div>
                    <div className="kpi-foot">Principal + equity cleared</div>
                  </div>
                  <div className="kpi-card">
                    <div className="kpi-label"><span>Next EMI Due</span><span>{kpis.next_emi_due_date || '—'}</span></div>
                    <div className="kpi-value">{inr(kpis.next_emi_amount)}</div>
                    <div className="kpi-foot">{kpis.overdue_count > 0 ? `${kpis.overdue_count} overdue installment(s)` : 'On schedule'}</div>
                  </div>
                </div>
              )}

              {/* Graphs Row */}
              <div className="form-grid-2">
                <div className="card">
                  <div className="card-header"><div className="card-title">Monthly Payment Trends</div></div>
                  <div style={{ width: '100%', height: 230 }}>
                    <ResponsiveContainer>
                      <AreaChart data={monthlyPaymentsData}>
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.15)" />
                        <XAxis dataKey="month" stroke="var(--muted)" fontSize={11} />
                        <YAxis stroke="var(--muted)" fontSize={11} />
                        <Tooltip contentStyle={{ background: 'var(--bg-elevated)', border: '1px solid var(--border)', borderRadius: 10 }} />
                        <Legend />
                        <Area type="monotone" dataKey="paid" name="Paid (₹)" stroke="#10b981" fill="rgba(16,185,129,0.22)" />
                        <Area type="monotone" dataKey="failed" name="Failed (₹)" stroke="#ef4444" fill="rgba(239,68,68,0.18)" />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>
                </div>

                <div className="card">
                  <div className="card-header"><div className="card-title">Principal vs Interest (Next 12 EMIs)</div></div>
                  <div style={{ width: '100%', height: 230 }}>
                    <ResponsiveContainer>
                      <BarChart data={piData}>
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.15)" />
                        <XAxis dataKey="name" stroke="var(--muted)" fontSize={11} />
                        <YAxis stroke="var(--muted)" fontSize={11} />
                        <Tooltip contentStyle={{ background: 'var(--bg-elevated)', border: '1px solid var(--border)', borderRadius: 10 }} />
                        <Legend />
                        <Bar dataKey="principal" name="Principal" stackId="a" fill="#3b82f6" radius={[0, 0, 0, 0]} />
                        <Bar dataKey="interest" name="Interest" stackId="a" fill="#f59e0b" radius={[4, 4, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              </div>

              <div className="form-grid-2">
                <div className="card">
                  <div className="card-header"><div className="card-title">Outstanding vs Repaid</div></div>
                  <div style={{ width: '100%', height: 220 }}>
                    <ResponsiveContainer>
                      <PieChart>
                        <Pie data={balanceDonut} dataKey="value" nameKey="name" innerRadius={58} outerRadius={84} paddingAngle={3}>
                          {balanceDonut.map((_, i) => <Cell key={i} fill={COLORS[i]} />)}
                        </Pie>
                        <Tooltip formatter={(val) => inr(val)} contentStyle={{ background: 'var(--bg-elevated)', border: '1px solid var(--border)', borderRadius: 10 }} />
                        <Legend />
                      </PieChart>
                    </ResponsiveContainer>
                  </div>
                </div>

                <div className="card">
                  <div className="card-header">
                    <div className="card-title">Recent Transactions &amp; Alerts</div>
                    <button className="btn btn-ghost btn-sm" onClick={() => setPage('transactions')}>View All</button>
                  </div>
                  {(summary?.payments || []).slice(0, 4).map((p) => (
                    <div className="kv-row" key={p.payment_id}>
                      <span>{p.payment_date} · {p.payment_method}</span>
                      <span style={{ display: 'flex', gap: 8, alignItems: 'center' }}><strong>{inr(p.payment_amount)}</strong><span className={`badge ${p.payment_status}`}>{p.payment_status}</span></span>
                    </div>
                  ))}
                  {(summary?.notifications || []).slice(0, 2).map((n) => (
                    <div className="kv-row" key={n.id} style={{ fontSize: 12, color: 'var(--muted)' }}>
                      <span>{n.message}</span>
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}

          {/* === PAGE 2: MY LOANS & DETAILS === */}
          {page === 'loans' && (
            <>
              {(summary?.loans || []).length === 0 ? (
                <div className="card"><p style={{ color: 'var(--muted)' }}>No active approved loans found. Open the AI Assistant to check eligibility.</p></div>
              ) : summary.loans.map((l) => {
                const pct = l.principal_amount > 0 ? Math.max(0, Math.min(100, Math.round(((l.principal_amount - l.outstanding_balance) / l.principal_amount) * 100))) : 0;
                const rem = (summary?.schedule || []).filter((s) => s.loan_id === l.loan_id && s.payment_status !== 'PAID').length;
                return (
                  <div className="card" key={l.loan_id}>
                    <div className="card-header">
                      <div className="card-title">{l.loan_type} Loan — <code>{l.loan_id}</code></div>
                      <span className={`badge ${l.loan_status}`}>{l.loan_status}</span>
                    </div>
                    <div className="kpi-grid" style={{ marginBottom: 14 }}>
                      <div><div className="kpi-label">Sanctioned / Disbursed</div><strong>{inr(l.principal_amount)}</strong></div>
                      <div><div className="kpi-label">Interest Rate</div><strong>{l.interest_rate}% p.a.</strong></div>
                      <div><div className="kpi-label">Monthly EMI</div><strong>{inr(l.emi_amount)}</strong></div>
                      <div><div className="kpi-label">Outstanding Principal</div><strong>{inr(l.outstanding_balance)}</strong></div>
                      <div><div className="kpi-label">Start → Maturity</div><span>{l.loan_start_date} → {l.maturity_date}</span></div>
                      <div><div className="kpi-label">Remaining Installments</div><strong>{rem} of {l.tenure_months}</strong></div>
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, color: 'var(--muted)', marginBottom: 4 }}>
                      <span>Repayment Progress</span><span>{pct}% completed</span>
                    </div>
                    <div className="progress-track"><div className="progress-fill" style={{ width: `${pct}%` }} /></div>
                    <div className="widget-grid" style={{ marginTop: 12 }}>
                      <button className="btn btn-primary btn-sm" onClick={() => { setPage('assistant'); sendMessage(`Show EMI modification options for ${l.loan_id}`); }}>Request EMI Change</button>
                      <button className="btn btn-ghost btn-sm" onClick={() => setPage('transactions')}>View Schedule</button>
                    </div>
                  </div>
                );
              })}
            </>
          )}

          {/* === PAGE 3: TRANSACTIONS & EMI SCHEDULE === */}
          {page === 'transactions' && (
            <>
              <div className="kpi-grid">
                <div className="kpi-card"><div className="kpi-label">Total Payments</div><div className="kpi-value">{(summary?.payments || []).length}</div></div>
                <div className="kpi-card"><div className="kpi-label">Successful</div><div className="kpi-value" style={{ color: 'var(--success)' }}>{(summary?.payments || []).filter((p) => p.payment_status === 'SUCCESS').length}</div></div>
                <div className="kpi-card"><div className="kpi-label">Failed</div><div className="kpi-value" style={{ color: 'var(--danger)' }}>{(summary?.payments || []).filter((p) => p.payment_status === 'FAILED').length}</div></div>
                <div className="kpi-card"><div className="kpi-label">Overdue Installments</div><div className="kpi-value" style={{ color: 'var(--warning)' }}>{kpis.overdue_count || 0}</div></div>
              </div>

              <div className="card">
                <div className="card-header">
                  <div className="card-title">Payment Transactions</div>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <input className="input" style={{ width: 200, padding: '6px 10px' }} placeholder="Search ref / method…" value={txSearch} onChange={(e) => setTxSearch(e.target.value)} />
                    <select className="input" style={{ width: 140, padding: '6px 10px' }} value={txStatusFilter} onChange={(e) => setTxStatusFilter(e.target.value)}>
                      <option value="ALL">All Statuses</option>
                      <option value="SUCCESS">Success</option>
                      <option value="FAILED">Failed</option>
                      <option value="PENDING">Pending</option>
                    </select>
                  </div>
                </div>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead><tr><th>Transaction ID</th><th>Date</th><th>Loan</th><th>Amount</th><th>Method</th><th>Reference</th><th>Status</th><th>Notes</th></tr></thead>
                    <tbody>
                      {filteredPayments.map((p) => (
                        <tr key={p.payment_id}>
                          <td><code>{p.payment_id}</code></td>
                          <td>{p.payment_date}</td>
                          <td><code>{p.loan_id}</code></td>
                          <td>{inr(p.payment_amount)}</td>
                          <td>{p.payment_method}</td>
                          <td>{p.payment_reference || '—'}</td>
                          <td><span className={`badge ${p.payment_status}`}>{p.payment_status}</span></td>
                          <td>{p.failure_reason || 'Cleared'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="card">
                <div className="card-header"><div className="card-title">EMI Repayment Schedule</div></div>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead><tr><th>#</th><th>Due Date</th><th>Principal</th><th>Interest</th><th>EMI Amount</th><th>Paid</th><th>Status</th></tr></thead>
                    <tbody>
                      {(summary?.schedule || []).map((s) => (
                        <tr key={s.schedule_id}>
                          <td>{s.installment_number}</td>
                          <td>{s.due_date}</td>
                          <td>{inr(s.principal_due)}</td>
                          <td>{inr(s.interest_due)}</td>
                          <td>{inr(s.total_due)}</td>
                          <td>{inr(s.amount_paid)}</td>
                          <td><span className={`badge ${s.payment_status}`}>{s.payment_status}</span></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}

          {/* === PAGE 4: MY DOCUMENTS === */}
          {page === 'documents' && (
            <>
              <div className="card">
                <div className="card-header"><div className="card-title">Upload &amp; Verify Document</div></div>
                <form onSubmit={handleUploadDoc} style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
                  <select className="input" style={{ maxWidth: 220 }} value={uploadType} onChange={(e) => setUploadType(e.target.value)}>
                    <option value="BANK_STATEMENT">Bank Statement</option>
                    <option value="FORM_16">Form 16</option>
                    <option value="SALARY_SLIP">Salary Slip</option>
                    <option value="EMPLOYMENT_PROOF">Employment Proof</option>
                    <option value="VEHICLE_QUOTATION">Vehicle Quotation</option>
                    <option value="PAN">PAN Card (Test)</option>
                    <option value="AADHAAR">Aadhaar Card (Test)</option>
                  </select>
                  <label
                    className={`btn ${uploadFile ? 'btn-success' : 'btn-ghost'}`}
                    style={{ cursor: 'pointer' }}
                  >
                    <input
                      type="file"
                      accept=".pdf,.png,.jpg,.jpeg"
                      hidden
                      onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                    />
                    <IconUpload />
                    <span>{uploadFile ? uploadFile.name : 'Choose File'}</span>
                  </label>
                  <button className="btn btn-primary" type="submit" disabled={!uploadFile}><IconUpload /><span>Upload &amp; Verify</span></button>
                </form>
                {uploadPct > 0 && <div className="progress-track" style={{ marginTop: 10 }}><div className="progress-fill" style={{ width: `${uploadPct}%` }} /></div>}
                {uploadMsg && <p style={{ fontSize: 12.5, marginTop: 8 }}>{uploadMsg}</p>}
              </div>

              <div className="card">
                <div className="card-header"><div className="card-title">Documents on File</div></div>
                <div className="doc-grid">
                  {(docs.existing_documents || []).map((d) => (
                    <div className="doc-card" key={d.document_id}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                        <strong style={{ fontSize: 13.5 }}>{d.document_name}</strong>
                        <span className={`badge ${d.verification_status}`}>{d.verification_status.replace(/_/g, ' ')}</span>
                      </div>
                      <div style={{ fontSize: 12, color: 'var(--muted)', wordBreak: 'break-word' }}>{d.file_name}</div>
                      {d.verification_status === 'TEST_ONLY_UNVERIFIED' && <div style={{ fontSize: 11, color: 'var(--warning)' }}>identity verification unavailable - test document</div>}
                      <div style={{ display: 'flex', gap: 6, marginTop: 'auto' }}>
                        <button className="btn btn-ghost btn-sm" onClick={() => setDocPreview({ title: d.document_name, url: `/api/documents/${d.document_id}/download?inline=1` })}><IconEye /><span>Preview</span></button>
                        <a className="btn btn-primary btn-sm" href={`/api/documents/${d.document_id}/download`} target="_blank" rel="noreferrer"><IconDownload /><span>Download</span></a>
                      </div>
                    </div>
                  ))}
                  {(docs.uploaded_documents || []).map((u) => (
                    <div className="doc-card" key={u.document_id}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6 }}>
                        <strong style={{ fontSize: 13.5 }}>{u.document_type}</strong>
                        <span className={`badge ${u.verification_status}`}>{u.verification_status.replace(/_/g, ' ')}</span>
                      </div>
                      <div style={{ fontSize: 12, color: 'var(--muted)', wordBreak: 'break-word' }}>{u.original_filename}</div>
                      <div style={{ display: 'flex', gap: 6, marginTop: 'auto' }}>
                        <button className="btn btn-ghost btn-sm" onClick={() => setDocPreview({ title: u.original_filename, url: `/api/documents/${u.document_id}/download?inline=1` })}><IconEye /><span>Preview</span></button>
                        <a className="btn btn-primary btn-sm" href={`/api/documents/${u.document_id}/download`} target="_blank" rel="noreferrer"><IconDownload /><span>Download</span></a>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}

          {/* === PAGE 5: APPLICATIONS, REQUESTS & REPORTS === */}
          {page === 'reports' && (
            <>
              <div className="kpi-grid">
                <div className="kpi-card"><div className="kpi-label">Principal Repaid</div><div className="kpi-value">{inr(totalPrincipalRepaid)}</div></div>
                <div className="kpi-card"><div className="kpi-label">Interest Paid</div><div className="kpi-value">{inr(totalInterestPaid)}</div></div>
                <div className="kpi-card"><div className="kpi-label">Outstanding Balance</div><div className="kpi-value">{inr(kpis.total_outstanding)}</div></div>
                <div className="kpi-card"><div className="kpi-label">Credit Score (Synthetic)</div><div className="kpi-value">{summary?.credit?.latest_score ?? '—'}</div></div>
              </div>

              <div className="card">
                <div className="card-header"><div className="card-title">Loan Applications History</div></div>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead><tr><th>Application ID</th><th>Type</th><th>Amount</th><th>Tenure</th><th>Date</th><th>Status</th><th>Decision Notes</th></tr></thead>
                    <tbody>
                      {(summary?.applications || []).map((a) => (
                        <tr key={a.application_id}>
                          <td><code>{a.application_id}</code></td>
                          <td>{a.loan_type}</td>
                          <td>{inr(a.requested_amount)}</td>
                          <td>{a.requested_tenure_months}m</td>
                          <td>{a.application_date}</td>
                          <td><span className={`badge ${a.application_status}`}>{a.application_status.replace(/_/g, ' ')}</span></td>
                          <td>{a.rejection_reason || '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="card">
                <div className="card-header"><div className="card-title">Servicing &amp; Modification Requests</div></div>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead><tr><th>Request ID</th><th>Loan</th><th>Type</th><th>Status</th><th>Created</th></tr></thead>
                    <tbody>
                      {servicingReqs.length === 0 ? (
                        <tr><td colSpan={5} style={{ color: 'var(--muted)' }}>No servicing requests yet.</td></tr>
                      ) : servicingReqs.map((r) => (
                        <tr key={r.request_id}>
                          <td><code>{r.request_id}</code></td>
                          <td><code>{r.loan_id}</code></td>
                          <td>{r.request_type}</td>
                          <td><span className={`badge ${r.request_status}`}>{r.request_status}</span></td>
                          <td>{(r.created_at || '').slice(0, 10)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}

          {/* === PAGE 6: AI ASSISTANT & PROFILE === */}
          {page === 'assistant' && (
            <>
              <div className="chat-panel">
                <div className="chat-top">
                  <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
                    <div className="avatar" style={{ width: 30, height: 30 }}><IconBot /></div>
                    <div>
                      <div style={{ fontWeight: 700, fontSize: 13.5 }}>Sparx Loan Servicing Agent</div>
                      <div style={{ fontSize: 11, color: convEnded ? 'var(--warning)' : 'var(--success)' }}>
                        {sending ? activeStage || 'Processing…' : convEnded ? 'Conversation completed' : 'Online · Ready to help'}
                      </div>
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <button className="btn btn-ghost btn-sm" onClick={startNewChat}><IconPlus /><span>New Chat</span></button>
                    <button className="btn btn-ghost btn-sm" onClick={() => { setMessages([makeWelcome()]); setEvents([]); setConvEnded(false); }}><IconTrash /><span>Clear</span></button>
                  </div>
                </div>
                <div className="chat-messages" ref={chatScrollRef}>
                  {messages.map((m) => (
                    <div className={`bubble ${m.sender_type === 'CUSTOMER' ? 'user' : 'agent'}`} key={m.id}>
                      <div className="role-tag">{m.sender_type === 'CUSTOMER' ? user.display_name : 'AI Assistant'} {m.timestamp ? `· ${m.timestamp}` : ''}</div>
                      <MessageText text={m.message} />
                      {m.sender_type === 'AGENT' && (
                        <DynamicWidget
                          msg={m}
                          onSendStructured={(txt, extra) => sendMessage(txt, extra)}
                          onUploaded={(res) => {
                            setMessages((prev) => [...prev, { id: `up-${Date.now()}`, sender_type: 'AGENT', message: `Document uploaded (${res.verification_status}): ${res.verification_notes || ''}`, ui_action: 'TEXT' }]);
                            loadData();
                          }}
                          onProposalSubmitted={async (res) => {
                            if (conversationId) {
                              await apiFetch(`/api/chat/end-conversation?conversation_id=${conversationId}`, { method: 'POST' }).catch(() => {});
                            }
                            setConversationId(null);
                            setConvEnded(false);
                            setEvents([]);
                            setActiveRequestId(null);
                            setMessages([
                              {
                                id: `new-${Date.now()}`,
                                sender_type: 'AGENT',
                                message: `**Request Submitted!** ${res.message}\n\nThe previous conversation has been closed and a fresh chat is open. How else can I help you today?`,
                                ui_action: 'TEXT',
                                data: {},
                                timestamp: new Date().toLocaleTimeString('en-GB', { hour12: false }),
                              },
                            ]);
                            loadData();
                          }}
                        />
                      )}
                    </div>
                  ))}
                  {sending && (
                    <div className="bubble agent">
                      <div className="role-tag">{activeStage || 'Agents working…'}</div>
                      <div className="typing-dots"><span /><span /><span /></div>
                    </div>
                  )}
                  <div ref={endRef} />
                </div>
                <div className="quick-prompts">
                  {['What is my current loan status?', 'Am I eligible for a personal loan?', 'Show my payment history', 'Check my missing documents'].map((q) => (
                    <button key={q} className="chip-btn" onClick={() => sendMessage(q)} disabled={sending}>{q}</button>
                  ))}
                </div>
                <form className="chat-input-bar" onSubmit={(e) => { e.preventDefault(); sendMessage(input); }}>
                  <input value={input} onChange={(e) => setInput(e.target.value)} placeholder={convEnded ? 'Conversation ended — type to start a new one…' : 'Ask about your loans, EMI, payments, eligibility, or documents…'} disabled={sending} />
                  <button className="btn btn-primary" type="submit" disabled={sending || !input.trim()}><IconSend /><span>Send</span></button>
                </form>
              </div>

              <LiveExecutionFlow
                events={events}
                activeRequestId={activeRequestId}
                history={execHistory}
                onSelectHistory={(h) => { setEvents(h.events); setActiveRequestId(h.request_id); }}
              />
            </>
          )}

          {/* === CLEAN SYMMETRICAL PROFILE PAGE === */}
          {page === 'profile' && (
            <div className="ps-stack">
              <div className="ps-hero">
                <div className="ps-hero-left">
                  <div className="ps-avatar">{initials}</div>
                  <div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                      <h2 className="ps-name">{summary?.profile?.full_name || user.display_name}</h2>
                      <span className={`badge ${summary?.profile?.customer_status || 'ACTIVE'}`}>{summary?.profile?.customer_status || 'ACTIVE'}</span>
                    </div>
                    <div className="ps-sub">
                      <code>{summary?.profile?.customer_id}</code> · {summary?.profile?.email} · {summary?.profile?.city}, {summary?.profile?.state}
                    </div>
                  </div>
                </div>
                <button className="btn btn-primary" onClick={() => setPage('settings')}>
                  <IconShield /><span>Edit Profile &amp; Settings</span>
                </button>
              </div>

              <div className="ps-kpi-row">
                <div className="ps-kpi"><span>Monthly Income</span><strong>{inr(summary?.employment?.monthly_income)}</strong><small>{summary?.employment?.employer_name || '—'}</small></div>
                <div className="ps-kpi"><span>Credit Score</span><strong>{summary?.credit?.latest_score ?? '—'}</strong><small>Trend: {summary?.credit?.trend || 'STABLE'}</small></div>
                <div className="ps-kpi"><span>Active Loans</span><strong>{kpis.active_loans_count || 0}</strong><small>Outstanding: {inr(kpis.total_outstanding)}</small></div>
                <div className="ps-kpi"><span>Documents</span><strong>{kpis.documents_count || 0}</strong><small>Stored securely</small></div>
              </div>

              <div className="ps-two-col">
                <div className="card ps-card">
                  <div className="card-header"><div className="card-title">Personal &amp; Contact Information</div></div>
                  <div className="ps-dl">
                    <div><span>Full Name</span><strong>{summary?.profile?.full_name || '—'}</strong></div>
                    <div><span>Date of Birth</span><strong>{summary?.profile?.date_of_birth || '—'}</strong></div>
                    <div><span>Email Address</span><strong>{summary?.profile?.email || '—'}</strong></div>
                    <div><span>Phone Number</span><strong>{summary?.profile?.phone_number || '—'}</strong></div>
                    <div><span>Street Address</span><strong>{summary?.profile?.address || '—'}</strong></div>
                    <div><span>City / State / PIN</span><strong>{summary?.profile?.city}, {summary?.profile?.state} — {summary?.profile?.postal_code}</strong></div>
                  </div>
                </div>

                <div className="card ps-card">
                  <div className="card-header"><div className="card-title">Employment &amp; Verification</div></div>
                  <div className="ps-dl">
                    <div><span>Employer</span><strong>{summary?.employment?.employer_name || '—'}</strong></div>
                    <div><span>Employment Type</span><strong>{summary?.employment?.employment_type || '—'}</strong></div>
                    <div><span>Monthly Income</span><strong>{inr(summary?.employment?.monthly_income)}</strong></div>
                    <div><span>Work Experience</span><strong>{summary?.employment?.work_experience_years ?? 0} years</strong></div>
                    <div><span>Salary Credit Day</span><strong>{summary?.employment?.salary_credit_day ? `Day ${summary.employment.salary_credit_day}` : '—'}</strong></div>
                    <div><span>Employment Status</span><span className="badge ACTIVE">{summary?.employment?.employment_status || 'ACTIVE'}</span></div>
                  </div>
                </div>
              </div>

              <div className="card ps-card">
                <div className="card-header"><div className="card-title">Notifications &amp; Alerts</div></div>
                {(summary?.notifications || []).length === 0 ? (
                  <p style={{ color: 'var(--muted)', fontSize: 13.5 }}>No new alerts.</p>
                ) : (
                  <div className="ps-dl">
                    {summary.notifications.map((n) => (
                      <div key={n.id}>
                        <span style={{ color: 'var(--text-secondary)' }}>{n.message}</span>
                        <span className="badge">{n.notification_type}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* === CLEAN SYMMETRICAL SETTINGS PAGE === */}
          {page === 'settings' && (
            <div className="ps-stack">
              <div className="ps-two-col">
                <div className="card ps-card">
                  <div className="card-header">
                    <div>
                      <div className="card-title">Edit Profile Details</div>
                      <div style={{ fontSize: 12.5, color: 'var(--muted)', marginTop: 2 }}>Updates are saved directly to MySQL and logged in audit history.</div>
                    </div>
                  </div>
                  <form onSubmit={handleSaveProfile} className="ps-form">
                    <div className="form-grid-2">
                      <div className="field"><label>Email Address</label><input type="email" required value={editForm.email} onChange={(e) => setEditForm({ ...editForm, email: e.target.value })} /></div>
                      <div className="field"><label>Phone Number</label><input type="text" required value={editForm.phone_number} onChange={(e) => setEditForm({ ...editForm, phone_number: e.target.value })} /></div>
                    </div>
                    <div className="field"><label>Street Address</label><input type="text" value={editForm.address} onChange={(e) => setEditForm({ ...editForm, address: e.target.value })} /></div>
                    <div className="ps-three-col">
                      <div className="field"><label>City</label><input type="text" value={editForm.city} onChange={(e) => setEditForm({ ...editForm, city: e.target.value })} /></div>
                      <div className="field"><label>State</label><input type="text" value={editForm.state} onChange={(e) => setEditForm({ ...editForm, state: e.target.value })} /></div>
                      <div className="field"><label>Postal Code</label><input type="text" value={editForm.postal_code} onChange={(e) => setEditForm({ ...editForm, postal_code: e.target.value })} /></div>
                    </div>
                    <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginTop: 6 }}>
                      <button className="btn btn-primary" type="submit" disabled={editSaving}>{editSaving ? 'Saving…' : 'Save Changes'}</button>
                      {editMsg && <span style={{ fontSize: 13, color: editMsg.startsWith('Error') ? 'var(--danger)' : 'var(--success)', fontWeight: 600 }}>{editMsg}</span>}
                    </div>
                  </form>
                </div>

                <div className="ps-stack" style={{ gap: 16 }}>
                  <div className="card ps-card">
                    <div className="card-header"><div className="card-title">Appearance &amp; Theme</div></div>
                    <p style={{ fontSize: 13, color: 'var(--muted)', marginBottom: 14 }}>Choose your preferred workspace appearance.</p>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                      <button type="button" className={`btn ${theme === 'dark' ? 'btn-primary' : 'btn-ghost'}`} style={{ padding: '12px' }} onClick={() => { if (theme !== 'dark') toggleTheme(); }}>
                        <IconMoon /><span>Dark Mode</span>
                      </button>
                      <button type="button" className={`btn ${theme === 'light' ? 'btn-primary' : 'btn-ghost'}`} style={{ padding: '12px' }} onClick={() => { if (theme !== 'light') toggleTheme(); }}>
                        <IconSun /><span>Light Mode</span>
                      </button>
                    </div>
                  </div>

                  <div className="card ps-card">
                    <div className="card-header"><div className="card-title">Change Password</div></div>
                    <form onSubmit={handleChangePassword} className="ps-form">
                      <div className="field"><label>Current Password</label><input type="password" required value={curPwd} onChange={(e) => setCurPwd(e.target.value)} /></div>
                      <div className="field"><label>New Password (min. 8 characters)</label><input type="password" required minLength={8} value={newPwd} onChange={(e) => setNewPwd(e.target.value)} /></div>
                      <button className="btn btn-primary" type="submit">Update Password</button>
                      {pwdMsg && <p style={{ fontSize: 12.8, marginTop: 8, color: pwdMsg.startsWith('Error') ? 'var(--danger)' : 'var(--success)', fontWeight: 600 }}>{pwdMsg}</p>}
                    </form>
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      </main>

      {docPreview && (
        <div className="modal-backdrop" onClick={() => setDocPreview(null)}>
          <div className="modal-card" style={{ maxWidth: 980, width: '95%', maxHeight: '92vh', display: 'flex', flexDirection: 'column', padding: 16 }} onClick={(e) => e.stopPropagation()}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12, gap: 10 }}>
              <strong style={{ color: 'var(--accent)' }}>{docPreview.title}</strong>
              <button type="button" className="icon-btn" aria-label="Close document preview" title="Close" onClick={() => setDocPreview(null)} style={{ width: 34, height: 34, fontSize: 16, fontWeight: 700 }}>
                ✕
              </button>
            </div>
            <iframe title={docPreview.title} src={docPreview.url} style={{ width: '100%', height: '74vh', border: '1px solid var(--border)', borderRadius: 10, background: '#fff' }} />
          </div>
        </div>
      )}
    </div>
  );
}
