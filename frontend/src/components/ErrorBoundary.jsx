import React, { Component } from 'react';
import { AlertTriangle, RefreshCw, Home } from 'lucide-react';

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null, errorInfo: null };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, errorInfo) {
    console.error('ZELQORA Caught Unhandled Component Error:', error, errorInfo);
    this.setState({ errorInfo });
  }

  handleReset = () => {
    this.setState({ hasError: false, error: null, errorInfo: null });
    if (this.props.onReset) {
      this.props.onReset();
    }
  };

  handleReload = () => {
    window.location.reload();
  };

  render() {
    if (this.state.hasError) {
      if (this.props.fallback) {
        return this.props.fallback;
      }

      return (
        <div style={{
          minHeight: this.props.isModal ? 'auto' : '100vh',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          background: this.props.isModal ? 'rgba(var(--rgb-slate-900), 0.95)' : 'var(--color-ink-950)',
          padding: '24px',
          fontFamily: "'Inter', sans-serif",
          color: 'var(--color-slate-50)'
        }}>
          <div style={{
            maxWidth: '520px',
            width: '100%',
            background: 'var(--color-ink-850)',
            border: '1px solid rgba(var(--rgb-red-500), 0.4)',
            borderRadius: '16px',
            padding: '28px',
            boxShadow: '0 0 40px rgba(var(--rgb-red-500), 0.15)',
            textAlign: 'center'
          }}>
            <div style={{
              width: '54px',
              height: '54px',
              borderRadius: '14px',
              background: 'rgba(var(--rgb-red-500), 0.15)',
              border: '1px solid rgba(var(--rgb-red-500), 0.4)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              margin: '0 auto 18px auto'
            }}>
              <AlertTriangle size={28} color="var(--color-red-500)" />
            </div>

            <h3 style={{ fontSize: '1.25rem', fontWeight: 800, color: 'var(--color-white)', margin: '0 0 8px 0' }}>
              Fault Isolated by ZELQORA Guard
            </h3>

            <p style={{ fontSize: '0.85rem', color: 'var(--color-slate-400)', margin: '0 0 20px 0', lineHeight: 1.5 }}>
              A UI component encountered an unexpected state. The application state has been safely contained without crashing the telemetry engine.
            </p>

            {this.state.error && (
              <div style={{
                background: 'rgba(var(--rgb-black), 0.4)',
                border: '1px solid rgba(var(--rgb-white), 0.08)',
                borderRadius: '8px',
                padding: '12px',
                fontSize: '0.75rem',
                fontFamily: 'monospace',
                color: 'var(--color-red-300)',
                textAlign: 'left',
                marginBottom: '20px',
                maxHeight: '120px',
                overflowY: 'auto'
              }}>
                {this.state.error.toString()}
              </div>
            )}

            <div style={{ display: 'flex', gap: '12px', justifyContent: 'center' }}>
              <button
                onClick={this.handleReset}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                  background: 'rgba(var(--rgb-white), 0.1)',
                  border: '1px solid rgba(var(--rgb-white), 0.2)',
                  color: 'var(--color-white)',
                  padding: '10px 18px',
                  borderRadius: '8px',
                  fontWeight: 600,
                  fontSize: '0.85rem',
                  cursor: 'pointer'
                }}
              >
                <RefreshCw size={15} />
                <span>Recover Component</span>
              </button>

              <button
                onClick={this.handleReload}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                  background: 'linear-gradient(135deg, var(--color-cyan-500), var(--color-blue-500))',
                  border: 'none',
                  color: 'var(--color-white)',
                  padding: '10px 18px',
                  borderRadius: '8px',
                  fontWeight: 700,
                  fontSize: '0.85rem',
                  cursor: 'pointer'
                }}
              >
                <Home size={15} />
                <span>Reload Dashboard</span>
              </button>
            </div>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}
