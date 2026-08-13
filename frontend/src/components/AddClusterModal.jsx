import React, { useState, useEffect } from 'react';
import { X, Upload, Server, Sparkles, CheckCircle, RefreshCw } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function AddClusterModal({ onClose, onSubmit, onOpenDocs }) {
  const [name, setName] = useState('');
  const [provider, setProvider] = useState('Azure Red Hat OpenShift (ARO)');
  const [kubeconfigContent, setKubeconfigContent] = useState('');
  const [isMock, setIsMock] = useState(false);
  const [discoveredClusters, setDiscoveredClusters] = useState([]);
  const [loadingDiscovery, setLoadingDiscovery] = useState(false);

  useEffect(() => {
    fetchDiscoveredContexts();
  }, []);

  const fetchDiscoveredContexts = async () => {
    setLoadingDiscovery(true);
    try {
      const res = await fetch('http://127.0.0.1:8000/api/v1/clusters/discover');
      if (res.ok) {
        const data = await res.json();
        setDiscoveredClusters(data.discovered_clusters || []);
      }
    } catch (e) {
      console.warn('Local cluster discovery offline', e);
    } finally {
      setLoadingDiscovery(false);
    }
  };

  const selectDiscoveredContext = (ctx) => {
    soundFx.playClick();
    setName(ctx.context_name);
    setProvider(ctx.provider);
    setIsMock(false);
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!name) return;
    soundFx.playSuccess();
    onSubmit({
      name,
      provider,
      kubeconfig_content: kubeconfigContent,
      is_mock: isMock || !kubeconfigContent
    });
    onClose();
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-content" style={{ maxWidth: '620px' }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2>Register New Cluster</h2>
          <button className="close-btn" onClick={onClose}><X size={20} /></button>
        </div>

        {/* 1-Click Auto-Discovery Section */}
        {discoveredClusters.length > 0 && (
          <div style={{
            background: 'rgba(139, 92, 246, 0.08)',
            border: '1px solid rgba(139, 92, 246, 0.3)',
            borderRadius: '12px',
            padding: '14px',
            marginBottom: '20px'
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '0.85rem', fontWeight: 700, color: 'var(--accent-purple)' }}>
                <Sparkles size={16} />
                <span>Auto-Discovered Kubeconfig Contexts ({discoveredClusters.length})</span>
              </div>
              <button 
                type="button" 
                onClick={fetchDiscoveredContexts}
                style={{ background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', display: 'flex', alignItems: 'center' }}
                title="Refresh Discovered Contexts"
              >
                <RefreshCw size={12} />
              </button>
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
              {discoveredClusters.map((ctx) => (
                <button
                  key={ctx.context_name}
                  type="button"
                  onClick={() => selectDiscoveredContext(ctx)}
                  style={{
                    background: name === ctx.context_name ? 'rgba(139, 92, 246, 0.3)' : 'rgba(15, 23, 42, 0.8)',
                    border: `1px solid ${name === ctx.context_name ? 'var(--accent-purple)' : 'var(--border-color)'}`,
                    color: '#FFFFFF',
                    padding: '6px 12px',
                    borderRadius: '8px',
                    fontSize: '0.78rem',
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '6px'
                  }}
                >
                  <Server size={12} color="var(--accent-cyan)" />
                  <span>{ctx.context_name}</span>
                  <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)' }}>({ctx.provider})</span>
                </button>
              ))}
            </div>
          </div>
        )}

        <form onSubmit={handleSubmit}>
          <div className="form-group">
            <label className="form-label">Cluster Display Name</label>
            <input 
              type="text" 
              className="form-input" 
              placeholder="e.g. Enterprise OpenShift ARO Prod" 
              value={name} 
              onChange={(e) => setName(e.target.value)} 
              required 
            />
          </div>

          <div className="form-group">
            <label className="form-label">Cloud Provider / Distribution Platform</label>
            <select 
              className="form-input" 
              value={provider} 
              onChange={(e) => setProvider(e.target.value)}
            >
              <option value="Azure Red Hat OpenShift (ARO)">Red Hat OpenShift (Azure ARO)</option>
              <option value="Red Hat OpenShift (OCP)">Red Hat OpenShift (OCP On-Prem)</option>
              <option value="Azure AKS">Azure AKS</option>
              <option value="AWS EKS">AWS EKS</option>
              <option value="Google GKE">Google GKE</option>
              <option value="Docker Desktop K8s">Docker Desktop K8s</option>
              <option value="Bare-Metal / On-Prem">Bare-Metal / On-Prem</option>
              <option value="Kind / Minikube">Kind / Minikube Local</option>
            </select>
          </div>

          <div className="form-group">
            <label className="form-label">ServiceAccount Kubeconfig (Read-Only RBAC)</label>
            <textarea 
              className="form-textarea" 
              rows={4} 
              placeholder="Paste your OpenShift / Kubernetes kubeconfig YAML content here..." 
              value={kubeconfigContent} 
              onChange={(e) => setKubeconfigContent(e.target.value)}
            />
            <p style={{ fontSize: '0.75rem', color: 'var(--text-muted)', marginTop: '6px' }}>
              🔒 Compatible with Red Hat OpenShift, AKS, EKS & GKE via standard ServiceAccount read-only RBAC tokens (`get`, `list` on pods, nodes, namespaces).
            </p>
          </div>

          <div className="form-group" style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <input 
              type="checkbox" 
              id="mockCheck" 
              checked={isMock} 
              onChange={(e) => setIsMock(e.target.checked)} 
              style={{ width: '18px', height: '18px', cursor: 'pointer' }}
            />
            <label htmlFor="mockCheck" style={{ fontSize: '0.85rem', color: 'var(--text-secondary)', cursor: 'pointer' }}>
              Use simulated cluster data for testing/demo (No credentials needed)
            </label>
          </div>

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '24px' }}>
            {onOpenDocs ? (
              <button 
                type="button" 
                onClick={() => { onClose(); onOpenDocs(); }}
                style={{ background: 'transparent', border: 'none', color: '#C084FC', fontSize: '0.82rem', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '6px', textDecoration: 'underline' }}
              >
                📖 View Live Cluster Connection Guide & Helm commands
              </button>
            ) : <div />}
            <div style={{ display: 'flex', gap: '12px' }}>
              <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
              <button type="submit" className="btn btn-primary">Connect Cluster</button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
