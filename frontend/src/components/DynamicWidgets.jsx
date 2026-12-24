import React, { useState } from 'react';
import { apiFetch } from '../services/api';

export function DynamicWidget({ msg, onSendStructured, onUploaded, onProposalSubmitted }) {
  const [amount, setAmount] = useState(msg.data?.requested_amount || '');
  const [tenure, setTenure] = useState(msg.data?.requested_tenure_months || msg.data?.proposal?.tenure_months || '');
  const [customEmi, setCustomEmi] = useState(msg.data?.proposal?.estimated_emi || '');
  const [file, setFile] = useState(null);
  const [uploadStatus, setUploadStatus] = useState('');
  const [uploadResult, setUploadResult] = useState(null);
  const [submitting, setSubmitting] = useState(false);

  const action = msg.ui_action;
  const data = msg.data || {};

  if (action === 'LOAN_TYPE_SELECTION') {
    return (
      <div className="widget-card">
        <div style={{ fontSize: 12, color: 'var(--muted)' }}>Select Loan Type</div>
        <div className="widget-grid">
          {(data.options || []).map((opt) => (
            <button
              key={opt.value}
              className="btn btn-ghost"
              onClick={() => onSendStructured(`I want to apply for a ${opt.label}`, { loan_type: opt.value })}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </div>
    );
  }

  if (action === 'AMOUNT_INPUT') {
    return (
      <div className="widget-card">
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <input
            type="number"
            min={data.min || 10000}
            max={data.max || 5000000}
            placeholder="Amount in ₹"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            style={{ flex: 1, padding: '8px 10px', borderRadius: 6, border: '1px solid var(--border)', background: 'var(--surface)', color: 'var(--text)' }}
          />
          <button
            className="btn btn-primary"
            onClick={() => {
              const val = Number(amount);
              if (val > 0) onSendStructured(`₹${val.toLocaleString('en-IN')}`, { loan_type: data.loan_type, requested_amount: val });
            }}
          >
            Continue
          </button>
        </div>
      </div>
    );
  }

  if (action === 'TENURE_INPUT') {
    return (
      <div className="widget-card">
        <div className="widget-grid">
          {(data.options || [12, 24, 36, 48, 60]).map((m) => (
            <button
              key={m}
              className="btn btn-ghost"
              onClick={() => onSendStructured(`${m} months`, { loan_type: data.loan_type, requested_amount: data.requested_amount, requested_tenure: m })}
            >
              {m} months
            </button>
          ))}
        </div>
      </div>
    );
  }

  if (action === 'ELIGIBILITY_REPORT' && data.reports) {
    return (
      <div className="widget-card" style={{ maxWidth: 660 }}>
        <div style={{ fontWeight: 700, marginBottom: 8, fontSize: 13.5 }}>
          Eligibility Report — {data.customer_name} ({data.customer_id})
        </div>
        {data.reports.map((uw) => (
          <div key={uw.loan_type} style={{ borderTop: '1px solid var(--border-subtle)', paddingTop: 10, marginTop: 10 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, marginBottom: 8, flexWrap: 'wrap' }}>
              <strong style={{ fontSize: 13 }}>
                {uw.loan_type} Loan (₹{Number(uw.requested_amount).toLocaleString('en-IN')} / {uw.requested_tenure_months}m)
              </strong>
              <span className={`badge ${uw.assessment_status}`}>{uw.assessment_status.replace(/_/g, ' ')}</span>
            </div>
            <div style={{ display: 'grid', gap: 1 }}>
              {(uw.checks || []).map((c) => (
                <div
                  key={c.rule}
                  style={{
                    display: 'grid',
                    gridTemplateColumns: '175px 1fr auto',
                    alignItems: 'center',
                    gap: 10,
                    padding: '6px 8px',
                    borderRadius: 7,
                    background: 'var(--panel)',
                    fontSize: 12.2,
                  }}
                >
                  <span style={{ color: 'var(--text-secondary)', fontWeight: 600 }}>
                    {c.rule.replace(/_/g, ' ')}
                  </span>
                  <span style={{ color: 'var(--text)' }}>
                    {c.actual} <span style={{ color: 'var(--muted)', fontSize: 11.2 }}>(req: {c.required})</span>
                  </span>
                  <span className={`badge ${c.passed ? 'APPROVED' : 'FAILED'}`}>{c.outcome}</span>
                </div>
              ))}
            </div>
            {uw.risk_flags?.length > 0 && (
              <div style={{ marginTop: 6, padding: '6px 10px', borderRadius: 8, background: 'var(--danger-soft)', color: 'var(--danger)', fontSize: 11.8 }}>
                <strong>Risk Flags:</strong> {uw.risk_flags.join(' | ')}
              </div>
            )}
            <div style={{ fontSize: 11.8, color: 'var(--muted)', marginTop: 6 }}>
              <strong>Next Step:</strong> {uw.recommended_next_action}
            </div>
          </div>
        ))}
      </div>
    );
  }

  if (action === 'ELIGIBILITY_RESULT' && (data.underwriting || data.eligibility)) {
    const uw = data.underwriting || data.eligibility;
    const checks = uw.checks || [];
    const statusLabel = uw.assessment_status || uw.financial_eligibility;
    const rep = uw.repayment_history_summary;
    const cap = uw.repayment_capacity;
    return (
      <div className="widget-card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
          <strong>Underwriting Pre-Screen — {data.loan_type} Loan</strong>
          <span className={`badge ${statusLabel}`}>{statusLabel.replace(/_/g, ' ')}</span>
        </div>
        {checks.map((c) => (
          <div className="kv-row" key={c.rule}>
            <span>{c.rule.replace(/_/g, ' ')}</span>
            <span>
              {c.actual} <span style={{ color: 'var(--muted)' }}>(req: {c.required})</span>{' '}
              <span className={`badge ${c.passed ? 'PASS' : 'FAILED'}`}>{c.outcome || (c.passed ? 'PASS' : 'FAIL')}</span>
            </span>
          </div>
        ))}
        {rep && rep.total_installments_due > 0 && (
          <div className="kv-row">
            <span>Repayment History</span>
            <span>{rep.paid_on_time}/{rep.total_installments_due} on-time · {rep.late_payments} late · {rep.failed_payment_attempts} failed · {rep.currently_overdue} overdue</span>
          </div>
        )}
        {cap && cap.monthly_surplus != null && (
          <div className="kv-row">
            <span>Repayment Capacity (Surplus)</span>
            <strong>₹{Number(cap.monthly_surplus).toLocaleString('en-IN')}/mo</strong>
          </div>
        )}
        {uw.risk_flags?.length > 0 && (
          <div className="error-banner" style={{ marginTop: 8, marginBottom: 0 }}>
            <strong>Risk Flags:</strong> {uw.risk_flags.join(' | ')}
          </div>
        )}
        {data.options?.length > 0 && (
          <div className="widget-grid" style={{ marginTop: 10 }}>
            {data.options.map((opt) => (
              <button
                key={opt.value}
                className="btn btn-ghost"
                onClick={() => onSendStructured(`I want to apply for a ${opt.label}`, { loan_type: opt.value })}
              >
                Try {opt.label}
              </button>
            ))}
          </div>
        )}
      </div>
    );
  }

  if (action === 'DOCUMENT_UPLOAD') {
    const handleUpload = async () => {
      if (!file) return;
      setSubmitting(true);
      setUploadStatus('Extracting & validating via RAG + AI…');
      setUploadResult(null);
      try {
        const fd = new FormData();
        fd.append('file', file);
        fd.append('document_type', data.document_type || 'BANK_STATEMENT');
        const res = await apiFetch('/api/documents/upload', { method: 'POST', body: fd });
        setUploadResult(res);
        setUploadStatus(res.message);
        // Only auto-continue the loan workflow if the document is VALID & VERIFIED!
        if (res.verified && onUploaded) onUploaded(res);
      } catch (err) {
        setUploadStatus(`Upload failed: ${err.message}`);
      } finally {
        setSubmitting(false);
      }
    };

    return (
      <div className="widget-card">
        <div style={{ fontSize: 13, fontWeight: 600 }}>Upload Required: {data.document_name || data.document_type}</div>
        <div style={{ fontSize: 11.5, color: 'var(--muted)', margin: '4px 0 8px' }}>
          Accepted: {(data.accepted_formats || ['pdf', 'jpg', 'jpeg', 'png']).join(', ').toUpperCase()} · Validated via ChromaDB RAG + AI
        </div>
        <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', marginTop: 6 }}>
          <label
            className={`btn ${file ? 'btn-success' : 'btn-ghost'}`}
            style={{ cursor: 'pointer' }}
          >
            <input
              type="file"
              accept=".pdf,.jpg,.jpeg,.png"
              hidden
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
            <span>{file ? `✓ ${file.name}` : '↑ Choose File'}</span>
          </label>
          <button className="btn btn-primary" onClick={handleUpload} disabled={!file || submitting}>
            {submitting ? 'Validating…' : 'Submit & Verify Document'}
          </button>
          {uploadResult && (
            <span className={`badge ${uploadResult.verified ? 'APPROVED' : 'FAILED'}`}>
              {uploadResult.verified ? '✓ VERIFIED' : `✕ ${uploadResult.verification_status}`}
            </span>
          )}
        </div>
        {uploadStatus && (
          <div style={{ marginTop: 6, fontSize: 12, color: uploadResult?.verified ? '#6ee7b7' : (uploadResult ? '#fca5a5' : 'var(--muted)') }}>
            {uploadStatus}
          </div>
        )}
        {uploadResult?.rag_policies_used?.length > 0 && (
          <div style={{ marginTop: 4, fontSize: 11, color: 'var(--muted)' }}>
            RAG Policy Checked: <code>{uploadResult.rag_policies_used.join(' | ')}</code>
          </div>
        )}
      </div>
    );
  }

  if (action === 'LOAN_PROPOSAL' && data.proposal) {
    const annualRate = Number(data.proposal.annual_interest_rate_pct || 11);
    const r = annualRate / 1200;
    const uw = data.underwriting || data.eligibility || {};
    const cap = uw.repayment_capacity || {};
    const monthlyIncome = Number(cap.monthly_income || 0);
    const existingEmi = Number(uw.existing_monthly_emi || 0);
    const maxDtiPct = Number(cap.max_dti_ratio_pct || (data.loan_type === 'PERSONAL' ? 50 : 55));
    const maxSafeTotalEmi = monthlyIncome > 0 ? Math.round((monthlyIncome * maxDtiPct) / 100) : 0;
    const maxSafeNewEmi = monthlyIncome > 0 ? Math.max(0, maxSafeTotalEmi - existingEmi) : 0;

    const pVal = Math.max(10000, Number(amount || data.proposal.principal || data.requested_amount || 100000));
    const minT = data.loan_type === 'HOME' ? 36 : 12;
    const maxT = data.loan_type === 'HOME' ? 360 : (data.loan_type === 'VEHICLE' ? 84 : 60);
    const nVal = Math.max(6, Math.min(maxT, Math.round(Number(tenure || data.proposal.tenure_months || data.requested_tenure_months || 36))));

    const calcEmi = (principal, months) => {
      if (r <= 0) return principal / months;
      const pow = Math.pow(1 + r, months);
      return (principal * r * pow) / (pow - 1);
    };

    const liveEmi = Math.round(calcEmi(pVal, nVal) * 100) / 100;
    const totalObligation = Math.round((existingEmi + liveEmi) * 100) / 100;
    const liveDti = monthlyIncome > 0 ? Math.round((totalObligation / monthlyIncome) * 10000) / 100 : null;
    const withinLimit = maxSafeNewEmi === 0 || liveEmi <= maxSafeNewEmi + 0.5;
    const liveTotalInterest = Math.max(0, Math.round((liveEmi * nVal - pVal) * 100) / 100);
    const baseEmi = Number(data.proposal.estimated_emi || liveEmi);
    const baseInterest = Math.max(0, Math.round((baseEmi * Number(data.proposal.tenure_months || nVal) - Number(data.proposal.principal || pVal)) * 100) / 100);
    const interestDelta = Math.round((baseInterest - liveTotalInterest) * 100) / 100;

    const setTenureSafe = (months) => {
      const clamped = Math.max(6, Math.min(maxT, Math.round(months)));
      setTenure(String(clamped));
      setCustomEmi(String(Math.round(calcEmi(pVal, clamped))));
    };

    const handleEmiChange = (valStr) => {
      setCustomEmi(valStr);
      const target = Number(valStr);
      const minInterest = pVal * r;
      if (target > minInterest * 1.01 && r > 0) {
        const computedMonths = Math.ceil(Math.log(target / (target - minInterest)) / Math.log(1 + r));
        if (Number.isFinite(computedMonths)) {
          setTenure(String(Math.max(6, Math.min(maxT, computedMonths))));
        }
      }
    };

    const submitProposal = async () => {
      setSubmitting(true);
      try {
        const res = await apiFetch('/api/loan-applications', {
          method: 'POST',
          body: JSON.stringify({
            loan_type: data.loan_type,
            requested_amount: pVal,
            requested_tenure_months: nVal,
          }),
        });
        setUploadStatus(res.message);
        if (onProposalSubmitted) onProposalSubmitted(res);
      } catch (err) {
        setUploadStatus(`Error: ${err.message}`);
      } finally {
        setSubmitting(false);
      }
    };

    return (
      <div className="widget-card" style={{ maxWidth: 640 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10, gap: 8, flexWrap: 'wrap' }}>
          <strong style={{ fontSize: 13.5 }}>Customize Tenure &amp; EMI — {data.loan_type} Loan</strong>
          <span className={`badge ${withinLimit ? 'APPROVED' : 'FAILED'}`}>
            {withinLimit ? 'WITHIN SAFE ELIGIBILITY' : 'EXCEEDS MONTHLY LIMIT'}
          </span>
        </div>

        {/* Per-Month Eligibility Ceiling */}
        {monthlyIncome > 0 && (
          <div style={{ padding: '9px 12px', borderRadius: 10, background: 'var(--panel)', border: '1px solid var(--border-subtle)', marginBottom: 12, fontSize: 12.2 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
              <span>Monthly Income: <strong>₹{monthlyIncome.toLocaleString('en-IN')}</strong></span>
              <span>Existing EMIs: <strong>₹{existingEmi.toLocaleString('en-IN')}</strong></span>
              <span>Max Safe New EMI ({maxDtiPct}% DTI): <strong style={{ color: 'var(--success)' }}>₹{maxSafeNewEmi.toLocaleString('en-IN')}/mo</strong></span>
            </div>
            {liveDti != null && (
              <div style={{ marginTop: 7 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.2, color: 'var(--muted)', marginBottom: 3 }}>
                  <span>Post-Loan DTI Ratio</span>
                  <strong style={{ color: withinLimit ? 'var(--success)' : 'var(--danger)' }}>{liveDti}% / {maxDtiPct}% max</strong>
                </div>
                <div className="progress-track">
                  <div
                    className={`progress-fill ${withinLimit ? '' : 'danger'}`}
                    style={{ width: `${Math.min(100, Math.round((liveDti / maxDtiPct) * 100))}%` }}
                  />
                </div>
              </div>
            )}
          </div>
        )}

        {/* Tenure Slider + Quick Buttons */}
        <div className="field" style={{ marginBottom: 10 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <label style={{ marginBottom: 0 }}>Tenure: <strong>{nVal} months</strong> ({(nVal / 12).toFixed(1)} yrs)</label>
            <div style={{ display: 'flex', gap: 5 }}>
              {[-12, -6, 6, 12].map((delta) => (
                <button
                  key={delta}
                  type="button"
                  className="btn btn-ghost btn-sm"
                  style={{ padding: '2px 7px', fontSize: 11 }}
                  onClick={() => setTenureSafe(nVal + delta)}
                >
                  {delta > 0 ? `+${delta}m` : `${delta}m`}
                </button>
              ))}
            </div>
          </div>
          <input
            type="range"
            min={minT}
            max={maxT}
            step={1}
            value={nVal}
            onChange={(e) => setTenureSafe(Number(e.target.value))}
            style={{ width: '100%', marginTop: 6, accentColor: 'var(--accent)' }}
          />
        </div>

        <div className="form-grid-2" style={{ gap: 10 }}>
          <div className="field" style={{ marginBottom: 8 }}>
            <label>Loan Amount (₹)</label>
            <input
              type="number"
              min={10000}
              step={10000}
              value={amount}
              onChange={(e) => {
                const v = e.target.value;
                setAmount(v);
                const np = Number(v);
                if (np >= 10000) setCustomEmi(String(Math.round(calcEmi(np, nVal))));
              }}
            />
          </div>
          <div className="field" style={{ marginBottom: 8 }}>
            <label>Desired Monthly EMI (₹/mo)</label>
            <input
              type="number"
              min={500}
              step={500}
              value={customEmi}
              onChange={(e) => handleEmiChange(e.target.value)}
            />
          </div>
        </div>

        {/* Live Recalculated Summary */}
        <div style={{ padding: '10px 12px', borderRadius: 10, background: 'var(--panel)', border: '1px solid var(--border-subtle)', marginBottom: 10 }}>
          <div className="kv-row" style={{ padding: '4px 0' }}><span>Interest Rate</span><strong>{annualRate}% p.a.</strong></div>
          <div className="kv-row" style={{ padding: '4px 0' }}>
            <span>Calculated Monthly EMI</span>
            <strong style={{ color: withinLimit ? 'var(--accent)' : 'var(--danger)', fontSize: 14.5 }}>₹{liveEmi.toLocaleString('en-IN')}/mo</strong>
          </div>
          <div className="kv-row" style={{ padding: '4px 0', borderBottom: 'none' }}>
            <span>Est. Total Interest ({nVal}m)</span>
            <span>
              <strong>₹{liveTotalInterest.toLocaleString('en-IN')}</strong>
              {interestDelta > 100 && <span style={{ color: 'var(--success)', fontSize: 11.5, marginLeft: 6 }}>(saves ₹{interestDelta.toLocaleString('en-IN')})</span>}
              {interestDelta < -100 && <span style={{ color: 'var(--warning)', fontSize: 11.5, marginLeft: 6 }}>(+₹{Math.abs(interestDelta).toLocaleString('en-IN')})</span>}
            </span>
          </div>
        </div>

        {!withinLimit && maxSafeNewEmi > 0 && (
          <div style={{ marginBottom: 10, padding: '8px 11px', borderRadius: 9, background: 'var(--danger-soft)', color: 'var(--danger)', fontSize: 12.2, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span>This EMI exceeds your safe monthly limit (₹{maxSafeNewEmi.toLocaleString('en-IN')}/mo). Increase tenure or reduce loan amount.</span>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setTenureSafe(maxT)}>
              Use Max Tenure ({maxT}m)
            </button>
          </div>
        )}

        <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
          <button className="btn btn-success" onClick={submitProposal} disabled={submitting || !withinLimit}>
            {submitting ? 'Submitting…' : 'Confirm & Submit for Manager Approval'}
          </button>
          <span style={{ fontSize: 11.2, color: 'var(--muted)' }}>Closes this chat &amp; opens a fresh one after submitting.</span>
        </div>
        {uploadStatus && <div style={{ marginTop: 6, fontSize: 12, color: 'var(--success)' }}>{uploadStatus}</div>}
      </div>
    );
  }

  if (action === 'EMI_OPTIONS' && data.recommendations) {
    const rec = data.recommendations;
    return (
      <div className="widget-card">
        <div style={{ fontWeight: 700, marginBottom: 6 }}>
          Recommended Monthly EMI Options — {data.loan_id}
        </div>
        <div className="kv-row">
          <span>Current EMI / Max Safe EMI</span>
          <strong>₹{Number(rec.current_emi).toLocaleString('en-IN')} / ₹{Number(rec.max_safe_emi).toLocaleString('en-IN')}</strong>
        </div>
        {rec.increase_options?.length > 0 && (
          <>
            <div style={{ fontSize: 12, color: '#6ee7b7', marginTop: 8, fontWeight: 600 }}>Increase Options (Save Interest)</div>
            <div className="widget-grid">
              {rec.increase_options.map((o) => (
                <button
                  key={`inc-${o.proposed_emi}`}
                  className="btn btn-ghost"
                  onClick={() => onSendStructured(`Change my monthly EMI to ₹${o.proposed_emi}`, { proposed_emi: o.proposed_emi })}
                >
                  ₹{Number(o.proposed_emi).toLocaleString('en-IN')}/mo · {o.revised_tenure_months}m (save ₹{Number(o.interest_difference).toLocaleString('en-IN')})
                </button>
              ))}
            </div>
          </>
        )}
        {rec.decrease_options?.length > 0 && (
          <>
            <div style={{ fontSize: 12, color: '#fcd34d', marginTop: 8, fontWeight: 600 }}>Decrease Options (Lower Monthly Burden)</div>
            <div className="widget-grid">
              {rec.decrease_options.map((o) => (
                <button
                  key={`dec-${o.proposed_emi}`}
                  className="btn btn-ghost"
                  onClick={() => onSendStructured(`Change my monthly EMI to ₹${o.proposed_emi}`, { proposed_emi: o.proposed_emi })}
                >
                  ₹{Number(o.proposed_emi).toLocaleString('en-IN')}/mo · {o.revised_tenure_months}m (+₹{Number(o.interest_difference).toLocaleString('en-IN')})
                </button>
              ))}
            </div>
          </>
        )}
      </div>
    );
  }

  if (action === 'EMI_MODIFICATION' && data.comparison) {
    const c = data.comparison;
    const submitMod = async () => {
      setSubmitting(true);
      try {
        const res = await apiFetch('/api/servicing-requests', {
          method: 'POST',
          body: JSON.stringify({ loan_id: data.loan_id, request_type: 'EMI_INCREASE', proposed_emi: c.proposed_emi }),
        });
        setUploadStatus(`Submitted (${res.approval_request?.approval_request_id}) — awaiting Bank Manager approval.`);
      } catch (err) {
        setUploadStatus(`Error: ${err.message}`);
      } finally {
        setSubmitting(false);
      }
    };
    return (
      <div className="widget-card">
        <div className="kv-row"><span>Outstanding Principal</span><strong>₹{Number(c.outstanding_principal).toLocaleString('en-IN')}</strong></div>
        <div className="kv-row"><span>Current EMI → Proposed EMI</span><strong>₹{Number(c.current_emi).toLocaleString('en-IN')} → ₹{Number(c.proposed_emi).toLocaleString('en-IN')}</strong></div>
        <div className="kv-row"><span>Remaining → Revised Tenure</span><strong>{c.current_remaining_tenure}m → {c.revised_tenure_months}m</strong></div>
        <div className="kv-row"><span>Estimated Interest Savings</span><strong>₹{Number(c.estimated_interest_savings).toLocaleString('en-IN')}</strong></div>
        <div style={{ marginTop: 10 }}>
          <button className="btn btn-success" onClick={submitMod} disabled={submitting}>
            {submitting ? 'Submitting…' : 'Confirm & Request Manager Approval'}
          </button>
          {uploadStatus && <div style={{ marginTop: 6, fontSize: 12, color: '#fcd34d' }}>{uploadStatus}</div>}
        </div>
      </div>
    );
  }

  return null;
}
