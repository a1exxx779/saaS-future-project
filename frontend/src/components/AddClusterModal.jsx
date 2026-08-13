import React, { useState } from 'react';
import { X, Upload, Server } from 'lucide-react';

export default function AddClusterModal({ onClose, onSubmit, onOpenDocs }) {
  const [name, setName] = useState('');
  const [provider, setProvider] = useState('Azure Red Hat OpenShift (ARO)');
  const [kubeconfigContent, setKubeconfigContent] = useState('');
  const [isMock, setIsMock] = useState(false);

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!name) return;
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
      <div className="modal-content" style={{ maxWidth: '580px' }} onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h2>Register New Cluster</h2>
          <button className="close-btn" onClick={onClose}><X size={20} /></button>
        </div>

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
              <option value="Bare-Metal / On-Prem">Bare-Metal / On-Prem</option>
              <option value="Kind / Minikube">Kind / Minikube Local</option>
            </select>
          </div>

          <div className="form-group">
            <label className="form-label">ServiceAccount Kubeconfig (Read-Only RBAC)</label>
            <textarea 
              className="form-textarea" 
              rows={5} 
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

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '28px' }}>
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
