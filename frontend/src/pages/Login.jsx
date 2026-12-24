import React, { useState } from 'react';
import { useAuth } from '../context/AuthContext.jsx';
import { apiFetch } from '../services/api';
import { IconCheck, IconShield, IconUpload } from '../components/Icons.jsx';

export default function Login({ initialMode = 'login', onBackHome }) {
  const { login } = useAuth();
  const [mode, setMode] = useState(initialMode); // 'login' | 'register' | 'forgot'
  const [showPwd, setShowPwd] = useState(false);
  const [showHelp, setShowHelp] = useState(false);
  const [filledUser, setFilledUser] = useState('');

  // Login state
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  // Forgot password state
  const [forgotId, setForgotId] = useState('');
  const [forgotMsg, setForgotMsg] = useState('');

  // Registration state
  const [reg, setReg] = useState({
    full_name: '',
    email: '',
    phone_number: '',
    city: 'Hyderabad',
    state: 'Telangana',
    password: '',
  });
  const [aadhaarFile, setAadhaarFile] = useState(null);
  const [panFile, setPanFile] = useState(null);
  const [verifyProgress, setVerifyProgress] = useState(0);
  const [verifyStage, setVerifyStage] = useState('');
  const [verifyResult, setVerifyResult] = useState(null);

  const handleLogin = async (e) => {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      await login(username.trim(), password);
    } catch (err) {
      setError(err.message || 'Invalid username or password.');
    } finally {
      setBusy(false);
    }
  };

  const handleForgot = async (e) => {
    e.preventDefault();
    setForgotMsg('');
    try {
      const res = await apiFetch('/api/auth/forgot-password', {
        method: 'POST',
        body: JSON.stringify({ identifier: forgotId.trim() }),
      });
      setForgotMsg(res.message);
    } catch (err) {
      setForgotMsg(err.message);
    }
  };

  const handleRegister = async (e) => {
    e.preventDefault();
    setError('');
    setVerifyResult(null);
    if (!aadhaarFile || !panFile) {
      setError('Please upload both your Aadhaar Card and PAN Card to verify your identity.');
      return;
    }
    setBusy(true);
    setVerifyProgress(20);
    setVerifyStage('Uploading Aadhaar & PAN securely…');

    const t1 = setTimeout(() => {
      setVerifyProgress(54);
      setVerifyStage('Extracting identity fields via PyMuPDF / OCR…');
    }, 450);
    const t2 = setTimeout(() => {
      setVerifyProgress(80);
      setVerifyStage('Verifying against KYC policy rules…');
    }, 950);

    try {
      const fd = new FormData();
      Object.entries(reg).forEach(([k, v]) => fd.append(k, v));
      fd.append('aadhaar_file', aadhaarFile);
      fd.append('pan_file', panFile);
      const resp = await fetch('/api/auth/register', { method: 'POST', body: fd });
      const data = await resp.json();
      clearTimeout(t1);
      clearTimeout(t2);
      setVerifyProgress(100);
      if (!resp.ok) {
        setVerifyStage('Verification error');
        setError(data.detail || 'Registration failed.');
        return;
      }
      setVerifyStage(data.verified ? 'Identity verified — account activated!' : 'Verification failed — please retry.');
      setVerifyResult(data);
    } catch (err) {
      clearTimeout(t1);
      clearTimeout(t2);
      setError(err.message || 'Network error during registration.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="split-auth">
      {/* === LEFT: Deep Forest Emerald Editorial Panel === */}
      <aside className="split-auth-hero">
        <div className="split-brand">
          <div className="split-brand-mark"><IconShield style={{ width: 19, height: 19 }} /></div>
          <div>
            <div className="split-brand-name">Sparx</div>
            <div className="split-brand-sub">LOAN SERVICING AGENT</div>
          </div>
        </div>

        <div className="split-hero-body">
          <h1 className="split-hero-h1">
            Your loan,<br />
            <span className="split-hero-italic">in focus.</span>
          </h1>
          <p className="split-hero-copy">
            Review your balance, explore repayment options and follow every servicing request with full policy evidence in one place.
          </p>

          {/* Signature Tilted Mint Statement Card */}
          <div className="mint-card-stack" aria-hidden="true">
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
        </div>

        <div className="split-hero-foot">
          Sparx Loan Servicing Agent / Workspace
        </div>
      </aside>

      {/* === RIGHT: Ultra-Clean Porcelain Auth Form === */}
      <main className="split-auth-form-side">
        <div className="split-form-wrap fade-in">
          {mode !== 'login' ? (
            <button type="button" className="split-back-link" onClick={() => { setMode('login'); setError(''); }}>
              ← Back to Sign in
            </button>
          ) : onBackHome ? (
            <button type="button" className="split-back-link" onClick={onBackHome}>
              ← Back to Home
            </button>
          ) : null}

          <div className="split-eyebrow">
            {mode === 'login' ? 'ACCOUNT ACCESS' : mode === 'register' ? 'NEW CUSTOMER ONBOARDING' : 'SECURITY RECOVERY'}
          </div>
          <h2 className="split-form-title">
            {mode === 'login' ? 'Welcome back.' : mode === 'register' ? 'Create an account.' : 'Reset password.'}
          </h2>
          <p className="split-form-sub">
            {mode === 'login'
              ? 'Sign in to your servicing workspace.'
              : mode === 'register'
              ? 'Verify your Aadhaar and PAN to activate instant access.'
              : 'Enter your registered ID or email for recovery instructions.'}
          </p>

          {error && <div className="split-error">{error}</div>}

          {mode === 'login' && (
            <form onSubmit={handleLogin}>
              <div className="split-field">
                <label>User ID or Email</label>
                <input
                  type="text"
                  placeholder="aarav001 or bankmanager001"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  required
                  autoFocus
                />
              </div>
              <div className="split-field">
                <label>Password</label>
                <div className="split-pwd-wrap">
                  <input
                    type={showPwd ? 'text' : 'password'}
                    placeholder="Enter your password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    required
                  />
                  <button type="button" className="split-show-btn" onClick={() => setShowPwd((v) => !v)}>
                    {showPwd ? 'Hide' : 'Show'}
                  </button>
                </div>
              </div>

              <button type="submit" className="split-submit-btn" disabled={busy}>
                {busy ? 'Signing in…' : 'Sign in'}
              </button>

              <div className="split-switch-row">
                New here?{' '}
                <button type="button" className="split-link-btn" onClick={() => { setMode('register'); setError(''); setVerifyResult(null); }}>
                  Create an account
                </button>
              </div>

              <div className="split-help-block">
                <button
                  type="button"
                  className="split-help-toggle"
                  onClick={() => setShowHelp((v) => !v)}
                  aria-expanded={showHelp}
                >
                  <span className={`split-chevron ${showHelp ? 'is-open' : ''}`}>▸</span>
                  Need access or a password reset?
                </button>
                <div className={`split-help-collapse ${showHelp ? 'is-open' : ''}`}>
                  <div className="split-help-collapse-inner">
                    <div className="split-help-body">
                      <div style={{ fontWeight: 700, marginBottom: 8, color: '#0e1e21', fontSize: 12.5 }}>
                        Demo Accounts — click any row to autofill
                      </div>
                      {[
                        { label: 'Aarav Sharma (CUST001)', user: 'aarav001', pwd: 'Aarav@Demo2026!' },
                        { label: 'Meera Reddy (CUST002)', user: 'meera002', pwd: 'Meera@Demo2026!' },
                        { label: 'Rohan Verma (CUST003)', user: 'rohan003', pwd: 'Rohan@Demo2026!' },
                        { label: 'Sana Khan (CUST004)', user: 'sana004', pwd: 'Sana@Demo2026!' },
                        { label: 'Bank Manager', user: 'bankmanager001', pwd: 'Manager@Demo2026!' },
                      ].map((acc) => (
                        <button
                          key={acc.user}
                          type="button"
                          className={`split-acc-row ${filledUser === acc.user ? 'is-filled' : ''}`}
                          onClick={() => {
                            setUsername(acc.user);
                            setPassword(acc.pwd);
                            setFilledUser(acc.user);
                            setError('');
                            setTimeout(() => setFilledUser(''), 1400);
                          }}
                        >
                          <span className="split-acc-name">{acc.label}</span>
                          <span className="split-acc-creds">
                            {filledUser === acc.user ? '✓ Filled' : <><code>{acc.user}</code> / <code>{acc.pwd}</code></>}
                          </span>
                        </button>
                      ))}
                      <div style={{ marginTop: 10 }}>
                        <button type="button" className="split-link-btn" onClick={() => setMode('forgot')}>
                          Request password reset →
                        </button>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </form>
          )}

          {mode === 'forgot' && (
            <form onSubmit={handleForgot}>
              <div className="split-field">
                <label>Username, Customer ID, or Email</label>
                <input type="text" placeholder="e.g. CUST001 or aarav001" value={forgotId} onChange={(e) => setForgotId(e.target.value)} required />
              </div>
              {forgotMsg && <div className="split-info">{forgotMsg}</div>}
              <button type="submit" className="split-submit-btn">Send Reset Guidance</button>
            </form>
          )}

          {mode === 'register' && (
            <form onSubmit={handleRegister}>
              <div className="form-grid-2">
                <div className="split-field">
                  <label>Full Name</label>
                  <input type="text" required value={reg.full_name} onChange={(e) => setReg({ ...reg, full_name: e.target.value })} placeholder="As on Aadhaar / PAN" />
                </div>
                <div className="split-field">
                  <label>Phone Number</label>
                  <input type="text" required value={reg.phone_number} onChange={(e) => setReg({ ...reg, phone_number: e.target.value })} placeholder="+91 90000 00000" />
                </div>
              </div>
              <div className="split-field">
                <label>Email Address</label>
                <input type="email" required value={reg.email} onChange={(e) => setReg({ ...reg, email: e.target.value })} placeholder="you@example.com" />
              </div>
              <div className="form-grid-2">
                <div className="split-field">
                  <label>City</label>
                  <input type="text" required value={reg.city} onChange={(e) => setReg({ ...reg, city: e.target.value })} />
                </div>
                <div className="split-field">
                  <label>State</label>
                  <input type="text" required value={reg.state} onChange={(e) => setReg({ ...reg, state: e.target.value })} />
                </div>
              </div>
              <div className="split-field">
                <label>Password (min. 8 characters)</label>
                <input type="password" required minLength={8} value={reg.password} onChange={(e) => setReg({ ...reg, password: e.target.value })} placeholder="Create a strong password" />
              </div>

              <div className="form-grid-2" style={{ marginBottom: 14 }}>
                <label className={`split-upload ${aadhaarFile ? 'has-file' : ''}`}>
                  <input type="file" accept=".pdf,.png,.jpg,.jpeg" hidden onChange={(e) => setAadhaarFile(e.target.files?.[0] || null)} />
                  {aadhaarFile ? <IconCheck /> : <IconUpload />}
                  <strong>Aadhaar Card</strong>
                  <span>{aadhaarFile ? aadhaarFile.name : 'PDF / JPG / PNG'}</span>
                </label>
                <label className={`split-upload ${panFile ? 'has-file' : ''}`}>
                  <input type="file" accept=".pdf,.png,.jpg,.jpeg" hidden onChange={(e) => setPanFile(e.target.files?.[0] || null)} />
                  {panFile ? <IconCheck /> : <IconUpload />}
                  <strong>PAN Card</strong>
                  <span>{panFile ? panFile.name : 'PDF / JPG / PNG'}</span>
                </label>
              </div>

              {(busy || verifyProgress > 0) && (
                <div style={{ marginBottom: 12 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5, color: '#526d71', marginBottom: 4 }}>
                    <span>{verifyStage}</span>
                    <span>{verifyProgress}%</span>
                  </div>
                  <div className="progress-track" style={{ background: '#e6eeec' }}>
                    <div className={`progress-fill ${verifyResult && !verifyResult.verified ? 'danger' : ''}`} style={{ width: `${verifyProgress}%` }} />
                  </div>
                </div>
              )}

              {verifyResult && (
                <div className={verifyResult.verified ? 'split-success' : 'split-error'} style={{ marginBottom: 12 }}>
                  <strong style={{ display: 'block', marginBottom: 4 }}>{verifyResult.message}</strong>
                  <div style={{ fontSize: 12 }}>Aadhaar: <strong>{verifyResult.checks?.aadhaar?.status}</strong> — {verifyResult.checks?.aadhaar?.reason}</div>
                  <div style={{ fontSize: 12 }}>PAN: <strong>{verifyResult.checks?.pan?.status}</strong> — {verifyResult.checks?.pan?.reason}</div>
                  {verifyResult.verified && (
                    <button type="button" className="split-submit-btn" style={{ marginTop: 10 }} onClick={() => { setUsername(verifyResult.username); setMode('login'); }}>
                      Sign in as {verifyResult.username}
                    </button>
                  )}
                </div>
              )}

              <button type="submit" className="split-submit-btn" disabled={busy}>
                {busy ? 'Verifying via AI / RAG…' : 'Verify & Create Account'}
              </button>
              <p style={{ fontSize: 11.2, color: '#647b7e', marginTop: 10, textAlign: 'center' }}>
                Raw Aadhaar/PAN numbers are never stored or exposed.
              </p>
            </form>
          )}
        </div>
      </main>
    </div>
  );
}
