import React, { useEffect, useMemo, useState } from 'react';
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend,
  Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts';
import { useAuth } from '../context/AuthContext.jsx';
import { useTheme } from '../context/ThemeContext.jsx';
import { apiFetch } from '../services/api';
import LiveExecutionFlow from '../components/LiveExecutionFlow.jsx';
import MessageText from '../components/MessageText.jsx';
import {
  IconBell, IconBot, IconBuilding, IconChart, IconDownload, IconEye,
  IconFile, IconLogout, IconMoon, IconSend, IconShield, IconSun, IconUsers, IconWallet,
} from '../components/Icons.jsx';

const inr = (v) => `₹${Number(v || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
const COLORS = ['#0f766e', '#10b981', '#d97706', '#dc2626', '#155e75'];

export default function ManagerPortal() {
  const { user, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const [page, setPage] = useState('overview'); // overview | customers | loans | payments | approvals | monitoring
  const [sidebarCollapsed, setSidebarCollapsed] = useState(true);
  const [profileMenuOpen, setProfileMenuOpen] = useState(false);

  const [stats, setStats] = useState(null);
  const [analytics, setAnalytics] = useState(null);
  const [approvals, setApprovals] = useState([]);
  const [customers, setCustomers] = useState([]);
  const [feedback, setFeedback] = useState('');

  // Search / filters
  const [custSearch, setCustSearch] = useState('');
  const [loanSearch, setLoanSearch] = useState('');
  const [loanTypeFilter, setLoanTypeFilter] = useState('ALL');

  // Detailed customer report drawer
  const [detailCust, setDetailCust] = useState(null);
  const [detailReport, setDetailReport] = useState(null);
  const [detailTab, setDetailTab] = useState('Profile');

  // Inline PDF viewer & decision modal
  const [pdfPreview, setPdfPreview] = useState(null);
  const [modal, setModal] = useState(null);
  const [comments, setComments] = useState('');

  // Read-only AI Analyst + Live Multi-Agent Monitoring
  const [selectedCust, setSelectedCust] = useState(null);
  const [askInput, setAskInput] = useState('');
  const [askLoading, setAskLoading] = useState(false);
  const [mgrMessages, setMgrMessages] = useState([]);
  const [mgrEvents, setMgrEvents] = useState([]);
  const [mgrReqId, setMgrReqId] = useState(null);
  const [execHistory, setExecHistory] = useState([]);

  // Loan Products & Policies management
  const [loanProducts, setLoanProducts] = useState([]);
  const [docTypes, setDocTypes] = useState([]);
  const [showAddProduct, setShowAddProduct] = useState(false);
  const [newProd, setNewProd] = useState({
    loan_type: '',
    minimum_income: 25000,
    minimum_credit_score: 650,
    minimum_employment_months: 6,
    max_dti_ratio_pct: 50,
    minimum_age: 21,
    maximum_age: 65,
    minimum_tenure: 12,
    maximum_tenure: 84,
    interest_rate_pct: 10.5,
    rule_description: '',
    required_doc_ids: ['DT_PAN', 'DT_AADHAAR', 'DT_SALARY_SLIP', 'DT_BANK_STMT'],
  });
  const [newProdPolicyFile, setNewProdPolicyFile] = useState(null);
  const [creatingProd, setCreatingProd] = useState(false);

  const loadAll = async () => {
    try {
      const [sRes, anRes, aRes, cRes, lpRes] = await Promise.all([
        apiFetch('/api/manager/dashboard/stats'),
        apiFetch('/api/manager/analytics'),
        apiFetch('/api/manager/pending-approvals'),
        apiFetch('/api/manager/customers?q='),
        apiFetch('/api/manager/loan-products').catch(() => ({ products: [], document_types: [] })),
      ]);
      setStats(sRes);
      setAnalytics(anRes);
      setApprovals(aRes.approvals || []);
      setLoanProducts(lpRes.products || []);
      setDocTypes(lpRes.document_types || []);
      const list = cRes.customers || [];
      setCustomers(list);
      if (!selectedCust && list.length > 0) setSelectedCust(list[0]);
    } catch (err) {
      setFeedback(err.message);
    }
  };

  const handleCreateProduct = async (e) => {
    e.preventDefault();
    setCreatingProd(true);
    try {
      const fd = new FormData();
      Object.entries(newProd).forEach(([k, v]) => {
        fd.append(k, Array.isArray(v) ? v.join(',') : String(v));
      });
      if (newProdPolicyFile) fd.append('policy_pdf', newProdPolicyFile);
      const resp = await fetch('/api/manager/loan-products', { method: 'POST', credentials: 'include', body: fd });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || 'Could not create loan product');
      setFeedback(data.message);
      setShowAddProduct(false);
      setNewProdPolicyFile(null);
      setNewProd({ ...newProd, loan_type: '', rule_description: '' });
      loadAll();
    } catch (err) {
      setFeedback(`Error: ${err.message}`);
    } finally {
      setCreatingProd(false);
    }
  };

  const toggleProduct = async (ruleId) => {
    try {
      await apiFetch(`/api/manager/loan-products/${ruleId}/toggle`, { method: 'PATCH' });
      loadAll();
    } catch (err) {
      setFeedback(`Error: ${err.message}`);
    }
  };

  useEffect(() => { loadAll(); }, []);

  const openCustomerReport = async (c) => {
    setDetailCust(c);
    setDetailTab('Profile');
    setDetailReport(null);
    try {
      const res = await apiFetch(`/api/manager/customers/${c.customer_id}/report`);
      setDetailReport(res);
    } catch (err) {
      setFeedback(`Report error: ${err.message}`);
    }
  };

  const downloadPdf = async (url, filename) => {
    try {
      const resp = await fetch(url, { credentials: 'include' });
      if (!resp.ok) throw new Error(`Download failed (${resp.status})`);
      const blob = await resp.blob();
      const bUrl = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = bUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(bUrl);
    } catch (err) {
      setFeedback(`PDF Error: ${err.message}`);
    }
  };

  const submitDecision = async () => {
    if (!modal) return;
    const ep = modal.action === 'APPROVED' ? 'approve' : modal.action === 'REJECTED' ? 'reject' : 'request-information';
    try {
      await apiFetch(`/api/manager/approvals/${modal.id}/${ep}`, {
        method: 'POST',
        body: JSON.stringify({ comments }),
      });
      setModal(null);
      setComments('');
      setFeedback(`Decision ${modal.action} recorded.`);
      loadAll();
    } catch (err) {
      setFeedback(`Error: ${err.message}`);
    }
  };

  const askAboutCustomer = async (e) => {
    e.preventDefault();
    if (!selectedCust || !askInput.trim() || askLoading) return;
    const q = askInput.trim();
    setAskLoading(true);
    setAskInput('');
    setMgrMessages((prev) => [...prev, { role: 'mgr', text: q }]);
    try {
      const res = await apiFetch(`/api/manager/customers/${selectedCust.customer_id}/ask`, {
        method: 'POST',
        body: JSON.stringify({ message: q }),
      });
      const evs = res.execution_events || [];
      const finalEv = evs.find((x) => x.event_type === 'FINAL_RESPONSE');
      setMgrMessages((prev) => [...prev, { role: 'ai', text: res.message }]);
      setMgrEvents(evs);
      setMgrReqId(res.request_id);
      setExecHistory((prev) => [
        { request_id: res.request_id, query: `${selectedCust.customer_id}: ${q}`, events: evs, total_ms: finalEv?.payload?.total_execution_ms ?? null },
        ...prev.slice(0, 14),
      ]);
    } catch (err) {
      setMgrMessages((prev) => [...prev, { role: 'ai', text: `Error: ${err.message}` }]);
    } finally {
      setAskLoading(false);
    }
  };

  const getPoints = (a) => {
    const ev = a.evidence_reference || {};
    if (Array.isArray(ev.rationale_points) && ev.rationale_points.length > 0) return ev.rationale_points;
    const raw = ev.narrative_rationale || a.agent_recommendation || '';
    return raw.split(/\n+|(?<=[.!?])\s+(?=[A-Z])/).map((s) => s.replace(/^[-•*]\s*/, '').trim()).filter(Boolean);
  };

  const filteredCustomers = useMemo(() => {
    const q = custSearch.trim().toLowerCase();
    return customers.filter((c) => !q || `${c.customer_id} ${c.full_name} ${c.city} ${c.employer_name || ''}`.toLowerCase().includes(q));
  }, [customers, custSearch]);

  const filteredLoans = useMemo(() => {
    const q = loanSearch.trim().toLowerCase();
    return (analytics?.loans || []).filter((l) => {
      if (loanTypeFilter !== 'ALL' && l.loan_type !== loanTypeFilter) return false;
      return !q || `${l.loan_id} ${l.customer_id} ${l.customer_name} ${l.loan_type}`.toLowerCase().includes(q);
    });
  }, [analytics, loanSearch, loanTypeFilter]);

  const pendingCount = approvals.filter((a) => a.approval_status === 'PENDING_MANAGER_APPROVAL').length;

  // EXACTLY 6 Manager Pages
  const navItems = [
    { id: 'overview', label: 'Overview Dashboard', icon: <IconChart /> },
    { id: 'customers', label: 'Customer Management', icon: <IconUsers /> },
    { id: 'loans', label: 'Loan Management', icon: <IconWallet /> },
    { id: 'payments', label: 'Payments & Collections', icon: <IconBell /> },
    { id: 'approvals', label: 'Applications & Approvals', icon: <IconFile />, badge: pendingCount || null },
    { id: 'monitoring', label: 'Reports & Agent Monitor', icon: <IconBot /> },
  ];

  const titles = {
    overview: { title: 'Manager Overview Dashboard', sub: 'Real-time portfolio KPIs, disbursements & collection analytics' },
    customers: { title: 'Customer Management', sub: 'Searchable customer directory with detailed 360° reports' },
    loans: { title: 'Loan Management', sub: 'Active & historical loan accounts with filtering' },
    payments: { title: 'Payments & Collections', sub: 'Collection trends, principal/interest totals & overdue tracking' },
    approvals: { title: 'Applications, Documents & Approvals', sub: 'Underwriting bullet rationale, PDF dossiers & review decisions' },
    monitoring: { title: 'Reports, Analytics & Agent Monitoring', sub: 'Read-only AI analyst, 6-tab live pipeline & audit logs' },
  };

  return (
    <div className={`portal-shell ${sidebarCollapsed ? 'is-collapsed' : ''}`}>
      <aside className="sidebar">
        <div className="sidebar-top-row">
          {!sidebarCollapsed && (
            <div className="sidebar-brand">
              <div className="mark"><IconBuilding /></div>
              <span className="sidebar-brand-text">Sparx Manager</span>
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
            <div className="topbar-title">{titles[page].title}</div>
            <div className="topbar-sub">{titles[page].sub}</div>
          </div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <button className="btn btn-ghost btn-sm" onClick={loadAll}>Refresh</button>
            <button className="icon-btn" onClick={toggleTheme} title="Toggle dark/light mode">{theme === 'dark' ? <IconSun /> : <IconMoon />}</button>
            <div className="profile-menu-wrap">
              <button type="button" className="profile-avatar-btn" onClick={() => setProfileMenuOpen((v) => !v)} title={user.display_name}>
                <span className="profile-avatar-circle">BM</span>
                <span style={{ fontSize: 12.5, fontWeight: 700 }}>Manager</span>
              </button>
              {profileMenuOpen && (
                <div className="profile-dropdown">
                  <div className="profile-dropdown-head">
                    <div style={{ fontWeight: 700, fontSize: 13.5 }}>{user.display_name}</div>
                    <div style={{ fontSize: 11.5, color: 'var(--muted)' }}>BANK_MANAGER</div>
                  </div>
                  <button type="button" className="profile-dropdown-item" onClick={() => { toggleTheme(); setProfileMenuOpen(false); }}>
                    {theme === 'dark' ? <IconSun /> : <IconMoon />}<span>{theme === 'dark' ? 'Light Mode' : 'Dark Mode'}</span>
                  </button>
                  <button type="button" className="profile-dropdown-item danger" onClick={logout}>
                    <IconLogout /><span>Logout</span>
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        <div className="content fade-in" key={page}>
          {feedback && (
            <div className="card" style={{ borderColor: 'var(--warning)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '10px 14px' }}>
              <span style={{ fontSize: 13, color: 'var(--warning)' }}>{feedback}</span>
              <button className="btn btn-ghost btn-sm" onClick={() => setFeedback('')}>Dismiss</button>
            </div>
          )}

          {/* === PAGE 1: MANAGER OVERVIEW DASHBOARD === */}
          {page === 'overview' && (
            <>
              <div className="kpi-grid">
                <div className="kpi-card"><div className="kpi-label">Total Customers</div><div className="kpi-value">{stats?.total_customers ?? '—'}</div><div className="kpi-foot">{stats?.active_loans ?? 0} active loans</div></div>
                <div className="kpi-card"><div className="kpi-label">Sanctioned / Disbursed</div><div className="kpi-value">{inr(analytics?.total_sanctioned)}</div><div className="kpi-foot">Across {(analytics?.loans || []).length} loans</div></div>
                <div className="kpi-card"><div className="kpi-label">Outstanding Amount</div><div className="kpi-value">{inr(stats?.total_outstanding)}</div><div className="kpi-foot">Collected: {inr(stats?.total_collected)}</div></div>
                <div className="kpi-card"><div className="kpi-label">Pending / Overdue</div><div className="kpi-value">{stats?.pending_applications ?? 0} / {stats?.overdue_count ?? 0}</div><div className="kpi-foot">Overdue: {inr(stats?.overdue_amount)}</div></div>
              </div>

              <div className="form-grid-2">
                <div className="card">
                  <div className="card-header"><div className="card-title">Monthly Payment Collections</div></div>
                  <div style={{ width: '100%', height: 240 }}>
                    <ResponsiveContainer>
                      <AreaChart data={analytics?.monthly_collections || []}>
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.15)" />
                        <XAxis dataKey="month" stroke="var(--muted)" fontSize={11} />
                        <YAxis stroke="var(--muted)" fontSize={11} />
                        <Tooltip contentStyle={{ background: 'var(--bg-elevated)', border: '1px solid var(--border)', borderRadius: 10 }} />
                        <Legend />
                        <Area type="monotone" dataKey="collected" name="Collected (₹)" stroke="#10b981" fill="rgba(16,185,129,0.22)" />
                        <Area type="monotone" dataKey="failed" name="Failed (₹)" stroke="#ef4444" fill="rgba(239,68,68,0.18)" />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>
                </div>
                <div className="card">
                  <div className="card-header"><div className="card-title">Monthly Loan Disbursements</div></div>
                  <div style={{ width: '100%', height: 240 }}>
                    <ResponsiveContainer>
                      <BarChart data={analytics?.monthly_disbursements || []}>
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.15)" />
                        <XAxis dataKey="month" stroke="var(--muted)" fontSize={11} />
                        <YAxis stroke="var(--muted)" fontSize={11} />
                        <Tooltip formatter={(v) => inr(v)} contentStyle={{ background: 'var(--bg-elevated)', border: '1px solid var(--border)', borderRadius: 10 }} />
                        <Bar dataKey="amount" name="Disbursed (₹)" fill="#3b82f6" radius={[6, 6, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              </div>

              <div className="form-grid-2">
                <div className="card">
                  <div className="card-header"><div className="card-title">Loan Portfolio Distribution</div></div>
                  <div style={{ width: '100%', height: 220 }}>
                    <ResponsiveContainer>
                      <PieChart>
                        <Pie data={analytics?.portfolio_distribution || []} dataKey="value" nameKey="name" innerRadius={56} outerRadius={84} paddingAngle={3}>
                          {(analytics?.portfolio_distribution || []).map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
                        </Pie>
                        <Tooltip formatter={(v) => inr(v)} contentStyle={{ background: 'var(--bg-elevated)', border: '1px solid var(--border)', borderRadius: 10 }} />
                        <Legend />
                      </PieChart>
                    </ResponsiveContainer>
                  </div>
                </div>
                <div className="card">
                  <div className="card-header"><div className="card-title">Payment Status Distribution</div></div>
                  <div style={{ width: '100%', height: 220 }}>
                    <ResponsiveContainer>
                      <PieChart>
                        <Pie data={analytics?.payment_status_distribution || []} dataKey="value" nameKey="name" innerRadius={56} outerRadius={84} paddingAngle={3}>
                          {(analytics?.payment_status_distribution || []).map((_, i) => <Cell key={i} fill={COLORS[(i + 1) % COLORS.length]} />)}
                        </Pie>
                        <Tooltip contentStyle={{ background: 'var(--bg-elevated)', border: '1px solid var(--border)', borderRadius: 10 }} />
                        <Legend />
                      </PieChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              </div>
            </>
          )}

          {/* === PAGE 2: CUSTOMER MANAGEMENT === */}
          {page === 'customers' && (
            <>
              <div className="card">
                <div className="card-header">
                  <div className="card-title">All Customers ({filteredCustomers.length})</div>
                  <input className="input" style={{ maxWidth: 280, padding: '7px 11px' }} placeholder="Search ID, name, city, employer…" value={custSearch} onChange={(e) => setCustSearch(e.target.value)} />
                </div>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead><tr><th>ID</th><th>Customer</th><th>Employer</th><th>Income / mo</th><th>Credit Score</th><th>Active Loans</th><th>Overdue</th><th>Action</th></tr></thead>
                    <tbody>
                      {filteredCustomers.map((c) => (
                        <tr key={c.customer_id}>
                          <td><code>{c.customer_id}</code></td>
                          <td><strong>{c.full_name}</strong><div style={{ fontSize: 11.5, color: 'var(--muted)' }}>{c.city}, {c.state}</div></td>
                          <td>{c.employer_name || '—'}</td>
                          <td>{inr(c.monthly_income)}</td>
                          <td><strong>{c.credit_score ?? '—'}</strong></td>
                          <td>{c.active_loans}</td>
                          <td><span className={`badge ${c.overdue_count > 0 ? 'OVERDUE' : 'COMPLETED'}`}>{c.overdue_count > 0 ? `${c.overdue_count} overdue` : 'Clear'}</span></td>
                          <td>
                            <button className="btn btn-primary btn-sm" onClick={() => openCustomerReport(c)}>Open Report</button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              {detailCust && (
                <div className="card" style={{ borderColor: 'var(--accent)' }}>
                  <div className="card-header">
                    <div className="card-title">360° Customer Report — {detailCust.full_name} ({detailCust.customer_id})</div>
                    <div style={{ display: 'flex', gap: 8 }}>
                      <button className="btn btn-primary btn-sm" onClick={() => setPdfPreview({ title: `${detailCust.full_name} (${detailCust.customer_id}) PDF`, url: `/api/manager/customers/${detailCust.customer_id}/report/pdf?inline=1`, downloadUrl: `/api/manager/customers/${detailCust.customer_id}/report/pdf`, filename: `${detailCust.customer_id}_Report.pdf` })}><IconEye /><span>View PDF</span></button>
                      <button className="btn btn-ghost btn-sm" onClick={() => setDetailCust(null)}>Close</button>
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 14 }}>
                    {['Profile', 'Loans', 'Transactions', 'Documents', 'AI Assessment'].map((t) => (
                      <button key={t} className={`btn btn-sm ${detailTab === t ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setDetailTab(t)}>{t}</button>
                    ))}
                  </div>
                  {!detailReport ? (
                    <div className="skeleton" style={{ height: 140 }} />
                  ) : (
                    <>
                      {detailTab === 'Profile' && (
                        <div>
                          <div className="kv-row"><span>Full Name</span><strong>{detailReport.customer.full_name}</strong></div>
                          <div className="kv-row"><span>Email</span><span>{detailReport.customer.email}</span></div>
                          <div className="kv-row"><span>City / State</span><span>{detailReport.customer.city}, {detailReport.customer.state}</span></div>
                          <div className="kv-row"><span>Credit Score</span><strong>{detailReport.summary.credit_investigation.latest_score} ({detailReport.summary.credit_investigation.trend})</strong></div>
                          <div className="kv-row"><span>Monthly Income</span><strong>{inr(detailReport.summary.repayment_capacity.monthly_income)}</strong></div>
                        </div>
                      )}
                      {detailTab === 'Loans' && (
                        <div>
                          {(detailReport.summary.existing_loans || []).length === 0 ? <p style={{ color: 'var(--muted)' }}>No existing approved loans.</p> : detailReport.summary.existing_loans.map((l) => (
                            <div className="kv-row" key={l.loan_id}><span><code>{l.loan_id}</code> ({l.loan_type})</span><strong>{inr(l.outstanding_balance)} outstanding · EMI {inr(l.emi_amount)}</strong></div>
                          ))}
                        </div>
                      )}
                      {detailTab === 'Transactions' && (
                        <div className="table-wrap">
                          <table className="data-table">
                            <thead><tr><th>Date</th><th>Amount</th><th>Method</th><th>Status</th><th>Notes</th></tr></thead>
                            <tbody>
                              {(detailReport.recent_payments || []).map((p, i) => (
                                <tr key={i}><td>{p.payment_date}</td><td>{inr(p.payment_amount)}</td><td>{p.payment_method}</td><td><span className={`badge ${p.payment_status}`}>{p.payment_status}</span></td><td>{p.failure_reason || 'Cleared'}</td></tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}
                      {detailTab === 'Documents' && (
                        <div>
                          {(detailReport.customer_documents || []).map((d) => (
                            <div className="kv-row" key={d.document_id}><span>{d.document_name} ({d.original_filename})</span><span className={`badge ${d.verification_status}`}>{d.verification_status}</span></div>
                          ))}
                        </div>
                      )}
                      {detailTab === 'AI Assessment' && (
                        <div>
                          {detailReport.underwriting_reports.map((uw) => (
                            <div key={uw.loan_type} className="widget-card">
                              <div className="kv-row"><strong>{uw.loan_type} Loan (DTI {uw.debt_to_income_ratio}%)</strong><span className={`badge ${uw.assessment_status}`}>{uw.assessment_status.replace(/_/g, ' ')}</span></div>
                              <ul style={{ margin: '8px 0 0 18px', fontSize: 12.5 }}>
                                {(uw.checks || []).map((ch, idx) => <li key={idx}><strong>[{ch.outcome}]</strong> {ch.rule}: {ch.actual} (req: {ch.required})</li>)}
                              </ul>
                            </div>
                          ))}
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}
            </>
          )}

          {/* === PAGE 3: LOAN MANAGEMENT === */}
          {page === 'loans' && (
            <>
              <div className="card">
                <div className="card-header">
                  <div>
                    <div className="card-title">Configured Loan Products &amp; Policies ({loanProducts.length})</div>
                    <div style={{ fontSize: 12, color: 'var(--muted)' }}>
                      Add custom loan types &amp; policy PDFs — changes update the AI chatbot &amp; eligibility engine immediately.
                    </div>
                  </div>
                  <button className="btn btn-primary btn-sm" onClick={() => setShowAddProduct(true)}>+ Add Loan Product</button>
                </div>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead><tr><th>Loan Type</th><th>Min Income</th><th>Min Score</th><th>Max DTI</th><th>Tenure</th><th>Policy</th><th>Status</th><th>Action</th></tr></thead>
                    <tbody>
                      {loanProducts.map((p) => (
                        <tr key={p.rule_id}>
                          <td><strong>{p.loan_type.replace(/_/g, ' ')}</strong></td>
                          <td>{inr(p.minimum_income)}/mo</td>
                          <td>{p.minimum_credit_score}</td>
                          <td>{p.max_dti_ratio_pct}%</td>
                          <td>{p.minimum_tenure}–{p.maximum_tenure}m</td>
                          <td>{p.policy ? <code>{p.policy.policy_id}</code> : <span style={{ color: 'var(--muted)' }}>Rule-based</span>}</td>
                          <td><span className={`badge ${p.is_active ? 'ACTIVE' : 'REJECTED'}`}>{p.is_active ? 'ACTIVE' : 'INACTIVE'}</span></td>
                          <td>
                            <button className="btn btn-ghost btn-sm" onClick={() => toggleProduct(p.rule_id)}>
                              {p.is_active ? 'Disable' : 'Enable'}
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="card">
                <div className="card-header">
                  <div className="card-title">All Loan Accounts ({filteredLoans.length})</div>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <input className="input" style={{ width: 200, padding: '6px 10px' }} placeholder="Search loan / customer…" value={loanSearch} onChange={(e) => setLoanSearch(e.target.value)} />
                    <select className="input" style={{ width: 150, padding: '6px 10px' }} value={loanTypeFilter} onChange={(e) => setLoanTypeFilter(e.target.value)}>
                      <option value="ALL">All Types</option>
                      {loanProducts.map((p) => (
                        <option key={p.loan_type} value={p.loan_type}>{p.loan_type.replace(/_/g, ' ')}</option>
                      ))}
                    </select>
                  </div>
                </div>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead><tr><th>Loan ID</th><th>Customer</th><th>Type</th><th>Sanctioned</th><th>Rate</th><th>Tenure</th><th>EMI</th><th>Outstanding</th><th>Status</th></tr></thead>
                    <tbody>
                      {filteredLoans.map((l) => (
                        <tr key={l.loan_id}>
                          <td><code>{l.loan_id}</code></td>
                          <td>{l.customer_name} <code>{l.customer_id}</code></td>
                          <td>{l.loan_type}</td>
                          <td>{inr(l.principal_amount)}</td>
                          <td>{l.interest_rate}%</td>
                          <td>{l.tenure_months}m</td>
                          <td>{inr(l.emi_amount)}</td>
                          <td><strong>{inr(l.outstanding_balance)}</strong></td>
                          <td><span className={`badge ${l.loan_status}`}>{l.loan_status}</span></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}

          {/* === PAGE 4: PAYMENTS & COLLECTIONS === */}
          {page === 'payments' && (
            <>
              <div className="kpi-grid">
                <div className="kpi-card"><div className="kpi-label">Total Collections</div><div className="kpi-value">{inr(stats?.total_collected)}</div></div>
                <div className="kpi-card"><div className="kpi-label">Principal Scheduled</div><div className="kpi-value">{inr(analytics?.total_principal_due)}</div></div>
                <div className="kpi-card"><div className="kpi-label">Interest Scheduled</div><div className="kpi-value">{inr(analytics?.total_interest_due)}</div></div>
                <div className="kpi-card"><div className="kpi-label">Overdue Amount</div><div className="kpi-value" style={{ color: 'var(--danger)' }}>{inr(stats?.overdue_amount)}</div></div>
              </div>
              <div className="card">
                <div className="card-header"><div className="card-title">Customer-Wise Payment History</div></div>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead><tr><th>Date</th><th>Customer</th><th>Loan</th><th>Amount</th><th>Method</th><th>Status</th><th>Notes</th></tr></thead>
                    <tbody>
                      {(analytics?.payments || []).map((p) => (
                        <tr key={p.payment_id}>
                          <td>{p.payment_date}</td>
                          <td>{p.customer_name} <code>{p.customer_id}</code></td>
                          <td><code>{p.loan_id}</code></td>
                          <td>{inr(p.payment_amount)}</td>
                          <td>{p.payment_method}</td>
                          <td><span className={`badge ${p.payment_status}`}>{p.payment_status}</span></td>
                          <td>{p.failure_reason || 'On time'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}

          {/* === PAGE 5: APPLICATIONS, DOCUMENTS & APPROVALS === */}
          {page === 'approvals' && (
            <>
              <div className="card">
                <div className="card-header">
                  <div>
                    <div className="card-title">Approval Requests Queue ({approvals.length})</div>
                    <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 2 }}>
                      Review structured underwriting points, inspect the PDF dossier, and record your authorized decision.
                    </div>
                  </div>
                </div>
                {approvals.length === 0 ? (
                  <p style={{ color: 'var(--muted)' }}>No approval requests in queue yet.</p>
                ) : (
                  <div style={{ display: 'grid', gap: 16 }}>
                    {approvals.map((a) => {
                      const ev = a.evidence_reference || {};
                      const calc = a.calculation_reference || {};
                      const pdfName = ev.pdf_filename || `${a.approval_request_id}_${a.customer_id}_Dossier.pdf`;
                      const points = getPoints(a);
                      const assessStatus = (ev.assessment_status || '').toUpperCase();
                      const isEligible = assessStatus === 'ELIGIBLE_FOR_FORMAL_REVIEW' || (a.agent_recommendation || '').toUpperCase().includes('ELIGIBLE_FOR_FORMAL_REVIEW');
                      const isIneligible = assessStatus === 'INELIGIBLE';
                      const bannerBg = isEligible ? 'var(--success-soft)' : isIneligible ? 'var(--danger-soft)' : 'var(--warning-soft)';
                      const bannerBorder = isEligible ? 'rgba(52, 211, 153, 0.36)' : isIneligible ? 'rgba(251, 113, 133, 0.36)' : 'rgba(245, 166, 91, 0.36)';
                      const bannerColor = isEligible ? 'var(--success)' : isIneligible ? 'var(--danger)' : 'var(--warning)';
                      const bannerLabel = isEligible
                        ? '✓ ELIGIBLE — All Mandatory Checks Passed'
                        : isIneligible
                        ? '✕ INELIGIBLE — Failed Mandatory Criteria'
                        : '⚠ MANUAL REVIEW — Check Highlighted Risk Points';
                      return (
                        <div
                          key={a.approval_request_id}
                          style={{
                            border: `1px solid ${bannerBorder}`,
                            borderRadius: 16,
                            background: 'var(--panel-2)',
                            overflow: 'hidden',
                            boxShadow: 'var(--shadow-sm)',
                          }}
                        >
                          {/* Eligibility Status Banner */}
                          <div
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              gap: 10,
                              flexWrap: 'wrap',
                              padding: '10px 18px',
                              background: bannerBg,
                              borderBottom: `1px solid ${bannerBorder}`,
                              color: bannerColor,
                              fontWeight: 700,
                              fontSize: 12.5,
                              letterSpacing: '0.02em',
                            }}
                          >
                            <span>{bannerLabel}</span>
                            <span className={`badge ${a.approval_status}`}>{a.approval_status.replace(/_/g, ' ')}</span>
                          </div>

                          {/* Card Header */}
                          <div
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              gap: 10,
                              flexWrap: 'wrap',
                              padding: '12px 18px',
                              borderBottom: '1px solid var(--border-subtle)',
                              background: 'var(--bg-elevated)',
                            }}
                          >
                            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                              <strong style={{ fontSize: 15 }}>{a.customer_name}</strong>
                              <code>{a.customer_id}</code>
                              <span style={{ color: 'var(--muted)', fontSize: 12 }}>·</span>
                              <span style={{ fontSize: 12.5, color: 'var(--text-secondary)', fontWeight: 600 }}>
                                {a.approval_request_id} · {a.request_type.replace(/_/g, ' ')}
                              </span>
                            </div>
                          </div>

                          {/* 4-Column Metric Strip */}
                          <div
                            style={{
                              display: 'grid',
                              gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))',
                              gap: 12,
                              padding: '14px 18px',
                              borderBottom: '1px solid var(--border-subtle)',
                            }}
                          >
                            <div>
                              <div className="kpi-label" style={{ marginBottom: 2 }}>Application / Loan</div>
                              <div style={{ fontWeight: 700, fontSize: 13 }}><code>{a.application_id || a.loan_id || '—'}</code></div>
                            </div>
                            <div>
                              <div className="kpi-label" style={{ marginBottom: 2 }}>Requested Change</div>
                              <div style={{ fontWeight: 600, fontSize: 13 }}>{a.requested_change}</div>
                            </div>
                            <div>
                              <div className="kpi-label" style={{ marginBottom: 2 }}>Estimated EMI</div>
                              <div style={{ fontWeight: 700, fontSize: 13.5 }}>{calc.estimated_emi ? `${inr(calc.estimated_emi)} / mo` : '—'}</div>
                            </div>
                            <div>
                              <div className="kpi-label" style={{ marginBottom: 2 }}>Post-Loan DTI</div>
                              <div style={{ fontWeight: 700, fontSize: 13.5 }}>{calc.debt_to_income_ratio != null ? `${calc.debt_to_income_ratio}%` : '—'}</div>
                            </div>
                          </div>

                          {/* Structured Bullet-Point Rationale */}
                          <div style={{ padding: '14px 18px' }}>
                            <div style={{ fontSize: 11.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--accent)', marginBottom: 8 }}>
                              Key Underwriting Points
                            </div>
                            <div
                              style={{
                                display: 'grid',
                                gap: 7,
                                padding: '12px 14px',
                                borderRadius: 10,
                                background: 'var(--panel)',
                                border: '1px solid var(--border-subtle)',
                                borderLeft: '3px solid var(--accent)',
                              }}
                            >
                              {points.map((pt, i) => {
                                const colon = pt.indexOf(':');
                                const hasLabel = colon > 0 && colon < 42;
                                const low = pt.toLowerCase();
                                const mark = low.includes('passed') || low.includes('eligible') && !low.includes('ineligible')
                                  ? { icon: '✓', color: '#10b981' }
                                  : low.includes('ineligible') || low.includes('fail') || low.includes('decline')
                                  ? { icon: '✕', color: '#ef4444' }
                                  : low.includes('risk') || low.includes('missing') || low.includes('overdue')
                                  ? { icon: '!', color: '#f59e0b' }
                                  : { icon: '•', color: 'var(--accent)' };
                                return (
                                  <div key={i} style={{ display: 'flex', gap: 9, fontSize: 12.8, lineHeight: 1.5, color: 'var(--text-secondary)', alignItems: 'flex-start' }}>
                                    <span style={{ color: mark.color, fontWeight: 800, flexShrink: 0, width: 14, textAlign: 'center' }}>{mark.icon}</span>
                                    <span>
                                      {hasLabel ? (
                                        <>
                                          <strong style={{ color: 'var(--text)' }}>{pt.slice(0, colon + 1)}</strong>
                                          {pt.slice(colon + 1)}
                                        </>
                                      ) : pt}
                                    </span>
                                  </div>
                                );
                              })}
                            </div>

                            {a.manager_comments && (
                              <div style={{ marginTop: 10, padding: '8px 12px', borderRadius: 8, background: 'var(--accent-soft)', fontSize: 12.5, color: 'var(--text)' }}>
                                <strong>Manager Comments:</strong> {a.manager_comments}
                              </div>
                            )}
                          </div>

                          {/* Footer: Attached PDF + Decision Controls */}
                          <div
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              gap: 10,
                              flexWrap: 'wrap',
                              padding: '12px 18px',
                              borderTop: '1px solid var(--border-subtle)',
                              background: 'var(--bg-elevated)',
                            }}
                          >
                            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                              <IconFile style={{ color: 'var(--accent)' }} />
                              <code style={{ fontSize: 11.5 }}>{pdfName}</code>
                              <button
                                className="btn btn-primary btn-sm"
                                onClick={() => setPdfPreview({
                                  title: `${a.approval_request_id} — ${a.customer_name} Dossier`,
                                  url: `/api/manager/approvals/${a.approval_request_id}/report/pdf?inline=1`,
                                  downloadUrl: `/api/manager/approvals/${a.approval_request_id}/report/pdf`,
                                  filename: pdfName,
                                })}
                              >
                                <IconEye /><span>View PDF</span>
                              </button>
                              <button className="btn btn-ghost btn-sm" onClick={() => downloadPdf(`/api/manager/approvals/${a.approval_request_id}/report/pdf`, pdfName)}>
                                <IconDownload /><span>Download</span>
                              </button>
                            </div>

                            {a.approval_status === 'PENDING_MANAGER_APPROVAL' && (
                              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                                <button className="btn btn-success btn-sm" onClick={() => setModal({ id: a.approval_request_id, action: 'APPROVED' })}>Approve</button>
                                <button className="btn btn-danger btn-sm" onClick={() => setModal({ id: a.approval_request_id, action: 'REJECTED' })}>Reject</button>
                                <button className="btn btn-warning btn-sm" onClick={() => setModal({ id: a.approval_request_id, action: 'INFO_REQUESTED' })}>Request More Info</button>
                              </div>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="card">
                <div className="card-header"><div className="card-title">All Loan Applications</div></div>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead><tr><th>App ID</th><th>Customer</th><th>Type</th><th>Amount</th><th>Tenure</th><th>Date</th><th>Status</th></tr></thead>
                    <tbody>
                      {(analytics?.applications || []).map((a) => (
                        <tr key={a.application_id}>
                          <td><code>{a.application_id}</code></td>
                          <td>{a.customer_name} <code>{a.customer_id}</code></td>
                          <td>{a.loan_type}</td>
                          <td>{inr(a.requested_amount)}</td>
                          <td>{a.requested_tenure_months}m</td>
                          <td>{a.application_date}</td>
                          <td><span className={`badge ${a.application_status}`}>{a.application_status.replace(/_/g, ' ')}</span></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}

          {/* === PAGE 6: REPORTS, ANALYTICS & AGENT MONITORING === */}
          {page === 'monitoring' && (
            <>
              <div className="card">
                <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center', marginBottom: 14 }}>
                  <select className="input" style={{ flex: '1 1 260px' }} value={selectedCust?.customer_id || ''} onChange={(e) => { const f = customers.find((c) => c.customer_id === e.target.value); if (f) { setSelectedCust(f); setMgrMessages([]); } }}>
                    {customers.map((c) => <option key={c.customer_id} value={c.customer_id}>{c.customer_id} — {c.full_name} (Score {c.credit_score ?? '—'})</option>)}
                  </select>
                  {selectedCust && (
                    <>
                      <button className="btn btn-primary btn-sm" onClick={() => setPdfPreview({ title: `${selectedCust.full_name} Report`, url: `/api/manager/customers/${selectedCust.customer_id}/report/pdf?inline=1`, downloadUrl: `/api/manager/customers/${selectedCust.customer_id}/report/pdf`, filename: `${selectedCust.customer_id}_Report.pdf` })}><IconEye /><span>View PDF Report</span></button>
                      <button className="btn btn-ghost btn-sm" onClick={() => downloadPdf(`/api/manager/customers/${selectedCust.customer_id}/report/pdf`, `${selectedCust.customer_id}_Report.pdf`)}><IconDownload /><span>Download PDF</span></button>
                    </>
                  )}
                </div>

                {selectedCust && (
                  <div className="chat-panel" style={{ height: 340, minHeight: 280 }}>
                    <div className="chat-top"><strong>Read-Only AI Analyst — {selectedCust.full_name}</strong></div>
                    <div className="chat-messages">
                      {mgrMessages.length === 0 && <div className="bubble agent">Ask anything about <strong>{selectedCust.full_name}</strong> — profile, payments, credit score, documents, or eligibility rationale.</div>}
                      {mgrMessages.map((m, i) => (
                        <div className={`bubble ${m.role === 'mgr' ? 'user' : 'agent'}`} key={i}>
                          <div className="role-tag">{m.role === 'mgr' ? 'Bank Manager' : `AI Analyst (${selectedCust.customer_id})`}</div>
                          <MessageText text={m.text} />
                        </div>
                      ))}
                      {askLoading && <div className="bubble agent"><div className="typing-dots"><span /><span /><span /></div></div>}
                    </div>
                    <form className="chat-input-bar" onSubmit={askAboutCustomer}>
                      <input value={askInput} onChange={(e) => setAskInput(e.target.value)} placeholder={`Ask about ${selectedCust.full_name}…`} disabled={askLoading} />
                      <button className="btn btn-primary" type="submit" disabled={askLoading || !askInput.trim()}><IconSend /><span>Ask</span></button>
                    </form>
                  </div>
                )}
              </div>

              <LiveExecutionFlow
                events={mgrEvents}
                activeRequestId={mgrReqId}
                history={execHistory}
                onSelectHistory={(h) => { setMgrEvents(h.events); setMgrReqId(h.request_id); }}
              />

              <div className="card">
                <div className="card-header"><div className="card-title">Recent System Audit Logs</div></div>
                <div className="table-wrap">
                  <table className="data-table">
                    <thead><tr><th>Time</th><th>Action</th><th>Customer</th><th>Performed By</th><th>Description</th></tr></thead>
                    <tbody>
                      {(analytics?.audit_logs || []).slice(0, 12).map((al) => (
                        <tr key={al.audit_id}>
                          <td>{(al.action_timestamp || '').replace('T', ' ').slice(0, 19)}</td>
                          <td><span className="badge">{al.action_type}</span></td>
                          <td><code>{al.customer_id || '—'}</code></td>
                          <td>{al.performed_by}</td>
                          <td>{al.description}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}

        </div>
      </main>

      {/* Pop-up PDF Viewer Modal */}
      {pdfPreview && (
        <div className="modal-backdrop" onClick={() => setPdfPreview(null)}>
          <div
            className="modal-card"
            style={{ maxWidth: 980, width: '95%', maxHeight: '92vh', display: 'flex', flexDirection: 'column', padding: 16 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12, gap: 10, flexWrap: 'wrap' }}>
              <div style={{ fontWeight: 700, fontSize: 15, color: 'var(--accent)' }}>
                {pdfPreview.title}
              </div>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                <button className="btn btn-primary btn-sm" onClick={() => downloadPdf(pdfPreview.downloadUrl, pdfPreview.filename)}>
                  <IconDownload /><span>Download</span>
                </button>
                <button
                  type="button"
                  className="icon-btn"
                  aria-label="Close PDF viewer"
                  title="Close"
                  onClick={() => setPdfPreview(null)}
                  style={{ width: 34, height: 34, fontSize: 16, fontWeight: 700 }}
                >
                  ✕
                </button>
              </div>
            </div>
            <iframe
              title={pdfPreview.title}
              src={pdfPreview.url}
              style={{ width: '100%', height: '74vh', border: '1px solid var(--border)', borderRadius: 10, background: '#fff' }}
            />
          </div>
        </div>
      )}

      {/* Add Loan Product & Policy Modal */}
      {showAddProduct && (
        <div className="modal-backdrop" onClick={() => setShowAddProduct(false)}>
          <div className="modal-card" style={{ maxWidth: 620, width: '95%', maxHeight: '92vh', overflowY: 'auto' }} onClick={(e) => e.stopPropagation()}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
              <h3 style={{ fontSize: 18 }}>Add New Loan Product &amp; Policy</h3>
              <button type="button" className="icon-btn" onClick={() => setShowAddProduct(false)} style={{ width: 32, height: 32, fontWeight: 700 }}>✕</button>
            </div>
            <form onSubmit={handleCreateProduct}>
              <div className="form-grid-2">
                <div className="field">
                  <label>Loan Type (e.g. EDUCATION, GOLD, BUSINESS)</label>
                  <input type="text" required placeholder="EDUCATION" value={newProd.loan_type} onChange={(e) => setNewProd({ ...newProd, loan_type: e.target.value })} />
                </div>
                <div className="field">
                  <label>Indicative Interest Rate (% p.a.)</label>
                  <input type="number" step="0.1" required value={newProd.interest_rate_pct} onChange={(e) => setNewProd({ ...newProd, interest_rate_pct: e.target.value })} />
                </div>
              </div>
              <div className="form-grid-2">
                <div className="field">
                  <label>Min Monthly Income (₹)</label>
                  <input type="number" required value={newProd.minimum_income} onChange={(e) => setNewProd({ ...newProd, minimum_income: e.target.value })} />
                </div>
                <div className="field">
                  <label>Min Credit Score</label>
                  <input type="number" required value={newProd.minimum_credit_score} onChange={(e) => setNewProd({ ...newProd, minimum_credit_score: e.target.value })} />
                </div>
              </div>
              <div className="form-grid-2">
                <div className="field">
                  <label>Max DTI Ratio (%)</label>
                  <input type="number" required value={newProd.max_dti_ratio_pct} onChange={(e) => setNewProd({ ...newProd, max_dti_ratio_pct: e.target.value })} />
                </div>
                <div className="field">
                  <label>Min Employment (months)</label>
                  <input type="number" required value={newProd.minimum_employment_months} onChange={(e) => setNewProd({ ...newProd, minimum_employment_months: e.target.value })} />
                </div>
              </div>
              <div className="form-grid-2">
                <div className="field">
                  <label>Tenure Range (months)</label>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <input type="number" value={newProd.minimum_tenure} onChange={(e) => setNewProd({ ...newProd, minimum_tenure: e.target.value })} />
                    <input type="number" value={newProd.maximum_tenure} onChange={(e) => setNewProd({ ...newProd, maximum_tenure: e.target.value })} />
                  </div>
                </div>
                <div className="field">
                  <label>Age Range (years)</label>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <input type="number" value={newProd.minimum_age} onChange={(e) => setNewProd({ ...newProd, minimum_age: e.target.value })} />
                    <input type="number" value={newProd.maximum_age} onChange={(e) => setNewProd({ ...newProd, maximum_age: e.target.value })} />
                  </div>
                </div>
              </div>
              <div className="field">
                <label>Policy Description</label>
                <textarea rows={2} placeholder="Eligibility summary & terms shown to customers…" value={newProd.rule_description} onChange={(e) => setNewProd({ ...newProd, rule_description: e.target.value })} />
              </div>
              <div className="field">
                <label>Mandatory Documents</label>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  {docTypes.slice(0, 10).map((dt) => {
                    const checked = newProd.required_doc_ids.includes(dt.document_type_id);
                    return (
                      <button
                        key={dt.document_type_id}
                        type="button"
                        className={`btn btn-sm ${checked ? 'btn-primary' : 'btn-ghost'}`}
                        onClick={() => setNewProd({
                          ...newProd,
                          required_doc_ids: checked
                            ? newProd.required_doc_ids.filter((id) => id !== dt.document_type_id)
                            : [...newProd.required_doc_ids, dt.document_type_id],
                        })}
                      >
                        {checked ? '✓ ' : ''}{dt.document_name}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="field">
                <label>Policy PDF (optional — auto-indexed into ChromaDB RAG!)</label>
                <label className={`btn ${newProdPolicyFile ? 'btn-success' : 'btn-ghost'}`} style={{ cursor: 'pointer', width: 'fit-content' }}>
                  <input type="file" accept=".pdf" hidden onChange={(e) => setNewProdPolicyFile(e.target.files?.[0] || null)} />
                  <span>{newProdPolicyFile ? `✓ ${newProdPolicyFile.name}` : '↑ Upload Policy PDF'}</span>
                </label>
              </div>
              <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 14 }}>
                <button type="button" className="btn btn-ghost" onClick={() => setShowAddProduct(false)}>Cancel</button>
                <button type="submit" className="btn btn-primary" disabled={creatingProd}>
                  {creatingProd ? 'Saving & Indexing…' : 'Save & Activate Loan Product'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {modal && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <h3 style={{ marginBottom: 6 }}>Confirm {modal.action}</h3>
            <p style={{ fontSize: 12.5, color: 'var(--muted)', marginBottom: 12 }}>Request ID: <code>{modal.id}</code></p>
            <div className="field">
              <label>{modal.action === 'APPROVED' ? 'Comments (optional)' : 'Reason / Missing Information (required)'}</label>
              <textarea rows={3} value={comments} onChange={(e) => setComments(e.target.value)} />
            </div>
            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
              <button className="btn btn-ghost" onClick={() => setModal(null)}>Cancel</button>
              <button className="btn btn-primary" onClick={submitDecision}>Confirm Decision</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
