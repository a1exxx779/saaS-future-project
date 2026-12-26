import React, { Component } from 'react';
import { AlertTriangle, RefreshCw } from 'lucide-react';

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
        <div className="zq-crash" role="alert">
          <div className="zq-crash-panel">
            <AlertTriangle size={28} aria-hidden="true" />
            <h1>This page stopped working</h1>
            <p>Something went wrong while showing it. Your clusters and their agents aren&apos;t affected.</p>
            {this.state.error && <pre>{this.state.error.toString()}</pre>}
            <div className="zq-row-wrap">
              <button type="button" className="btn btn-secondary" onClick={this.handleReset}>Try again</button>
              <button type="button" className="btn btn-primary" onClick={this.handleReload}>
                <RefreshCw size={14} aria-hidden="true" />
                <span>Reload the page</span>
              </button>
            </div>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}
