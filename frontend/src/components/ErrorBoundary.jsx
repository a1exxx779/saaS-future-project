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
          fontFamily: 'var(--font-body)',
          color: 'var(--color-slate-50)'
        }}>
          <div style={{
            maxWidth: '520px',
            width: '100%',
            background: 'var(--color-ink-850)',
            border: '1px solid rgba(var(--rgb-red-500), 0.4)',
            borderRadius: 'var(--radius-lg)',
            padding: '28px',
            textAlign: 'center'
          }}>
            <div style={{
              width: '54px',
              height: '54px',
              borderRadius: 'var(--radius-lg)',
              background: 'rgba(var(--rgb-red-500), 0.15)',
              border: '1px solid rgba(var(--rgb-red-500), 0.4)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              margin: '0 auto 18px auto'
            }}>
              <AlertTriangle size={28} color="var(--color-red-500)" />
            </div>

            <h3 style={{ fontSize: 'var(--text-xl)', fontWeight: 700, color: 'var(--color-white)', margin: '0 0 8px 0' }}>
              Fault Isolated by ZELQORA Guard
            </h3>

            <p style={{ fontSize: 'var(--text-sm)', color: 'var(--color-slate-400)', margin: '0 0 20px 0', lineHeight: 1.5 }}>
              A UI component encountered an unexpected state. The application state has been safely contained without crashing the telemetry engine.
            </p>

            {this.state.error && (
              <div style={{
                background: 'rgba(var(--rgb-black), 0.4)',
                border: '1px solid rgba(var(--rgb-white), 0.08)',
                borderRadius: 'var(--radius-sm)',
                padding: '12px',
                fontSize: 'var(--text-2xs)',
                fontFamily: 'var(--font-mono)',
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
                  borderRadius: 'var(--radius-sm)',
                  fontWeight: 600,
                  fontSize: 'var(--text-sm)',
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
                  background: 'var(--accent)',
                  border: 'none',
                  color: 'var(--on-accent)',
                  padding: '10px 18px',
                  borderRadius: 'var(--radius-sm)',
                  fontWeight: 700,
                  fontSize: 'var(--text-sm)',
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
