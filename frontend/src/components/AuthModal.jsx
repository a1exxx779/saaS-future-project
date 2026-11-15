import React, { useState } from 'react';
import { X, ShieldCheck } from 'lucide-react';

export default function AuthModal({ onClose, onAuthSuccess }) {
  const [isLogin, setIsLogin] = useState(true);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [inviteToken, setInviteToken] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setErrorMsg('');
    setSubmitting(true);

    const endpoint = isLogin ? '/api/v1/auth/login' : '/api/v1/auth/register';
    const payload = isLogin 
      ? { email, password } 
      : { email, password, full_name: fullName, invite_token: inviteToken.trim() || undefined };

    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Authentication failed.");
      }

      localStorage.setItem('zelqora_token', data.access_token);
      if (data.refresh_token) localStorage.setItem('zelqora_refresh_token', data.refresh_token);
      localStorage.setItem('zelqora_user', JSON.stringify(data.user));

      onAuthSuccess(data.user, data.access_token);
      onClose();
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  const handleDemoLogin = async () => {
    setEmail('admin@zelqora.io');
    setPassword('zelqora2026!');
    setErrorMsg('');
    setSubmitting(true);
    try {
      let res = await fetch('/api/v1/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: 'admin@zelqora.io', password: 'zelqora2026!' })
      });
      if (res.status === 401) {
        res = await fetch('/api/v1/auth/register', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email: 'admin@zelqora.io', password: 'zelqora2026!', full_name: 'Fleet Administrator' })
        });
      }
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Demo login failed");
      localStorage.setItem('zelqora_token', data.access_token);
      if (data.refresh_token) localStorage.setItem('zelqora_refresh_token', data.refresh_token);
      localStorage.setItem('zelqora_user', JSON.stringify(data.user));
      onAuthSuccess(data.user, data.access_token);
      onClose();
    } catch (err) {
      setErrorMsg(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content" style={{ maxWidth: '440px' }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2>{isLogin ? 'Sign In to ZELQORA' : 'Create ZELQORA Account'}</h2>
          <button className="close-btn" onClick={onClose}><X size={20} /></button>
        </div>

        <div style={{ display: 'flex', gap: '8px', marginBottom: '20px', background: 'rgba(0,0,0,0.3)', padding: '4px', borderRadius: '8px' }}>
          <button 
            type="button"
            className={`btn ${isLogin ? 'btn-primary' : 'btn-secondary'}`} 
            style={{ flex: 1, justifyContent: 'center', padding: '8px' }}
            onClick={() => { setIsLogin(true); setErrorMsg(''); }}
          >
            Sign In
          </button>
          <button 
            type="button"
            className={`btn ${!isLogin ? 'btn-primary' : 'btn-secondary'}`} 
            style={{ flex: 1, justifyContent: 'center', padding: '8px' }}
            onClick={() => { setIsLogin(false); setErrorMsg(''); }}
          >
            Register
          </button>
        </div>

        <div style={{ marginBottom: '16px' }}>
          <button
            type="button"
            className="btn btn-secondary"
            style={{ width: '100%', justifyContent: 'center', fontSize: '0.85rem', borderColor: 'rgba(6, 182, 212, 0.4)', color: '#22D3EE' }}
            onClick={handleDemoLogin}
            disabled={submitting}
          >
            ⚡ Quick Demo Admin Sign In (1-Click)
          </button>
        </div>

        {errorMsg && (
          <div style={{ background: 'rgba(239, 68, 68, 0.15)', border: '1px solid rgba(239, 68, 68, 0.3)', color: '#FCA5A5', padding: '10px 14px', borderRadius: '8px', marginBottom: '18px', fontSize: '0.85rem' }}>
            {errorMsg}
          </div>
        )}

        <form onSubmit={handleSubmit}>
          {!isLogin && (
            <>
              <div className="form-group">
                <label className="form-label">Full Name</label>
                <input 
                  type="text" 
                  className="form-input" 
                  placeholder="e.g. Alex Morgan" 
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  required
                />
              </div>
              <div className="form-group">
                <label className="form-label">Organization Invite Token <span style={{ color: 'var(--text-muted)', fontWeight: 400 }}>(optional)</span></label>
                <input 
                  type="text" 
                  className="form-input" 
                  placeholder="zq_inv_... (leave blank for new org)" 
                  value={inviteToken}
                  onChange={(e) => setInviteToken(e.target.value)}
                />
              </div>
            </>
          )}

          <div className="form-group">
            <label className="form-label">Email Address</label>
            <input 
              type="email" 
              className="form-input" 
              placeholder="devops@company.com" 
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>

          <div className="form-group">
            <label className="form-label">Password</label>
            <input 
              type="password" 
              className="form-input" 
              placeholder="••••••••••••" 
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </div>

          <button type="submit" className="btn btn-primary" style={{ width: '100%', justifyContent: 'center', marginTop: '10px' }} disabled={submitting}>
            <ShieldCheck size={18} />
            <span>{submitting ? 'Authenticating...' : (isLogin ? 'Sign In' : 'Create Account')}</span>
          </button>
        </form>
      </div>
    </div>
  );
}
