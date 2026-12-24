import React, { useState } from 'react';
import { useAuth } from './context/AuthContext.jsx';
import { ThemeProvider } from './context/ThemeContext.jsx';
import Home from './pages/Home.jsx';
import Login from './pages/Login.jsx';
import CustomerPortal from './pages/CustomerPortal.jsx';
import ManagerPortal from './pages/ManagerPortal.jsx';

function AppRoutes() {
  const { user, loading } = useAuth();
  const [view, setView] = useState('home'); // 'home' | 'login' | 'register'

  if (loading) {
    return (
      <div className="home-shell" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <div className="card" style={{ textAlign: 'center', padding: '28px 36px' }}>
          <div className="typing-dots" style={{ marginBottom: 10 }}><span /><span /><span /></div>
          <p style={{ color: 'var(--muted)', fontSize: 14 }}>Loading Sparx Loan Servicing Agent…</p>
        </div>
      </div>
    );
  }
  if (!user) {
    if (view === 'login' || view === 'register') {
      return <Login initialMode={view} onBackHome={() => setView('home')} />;
    }
    return <Home onSignIn={() => setView('login')} onSignUp={() => setView('register')} />;
  }
  return user.role === 'BANK_MANAGER' ? <ManagerPortal /> : <CustomerPortal />;
}

export default function App() {
  return (
    <ThemeProvider>
      <AppRoutes />
    </ThemeProvider>
  );
}
