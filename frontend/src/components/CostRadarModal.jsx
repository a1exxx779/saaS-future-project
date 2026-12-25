import React, { useState, useEffect, useCallback } from 'react';
import { apiFetch } from '../api/client';
import { DollarSign, RefreshCw, Settings } from 'lucide-react';
import Modal from './Modal';

export default function CostRadarModal({ onClose }) {
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [showConfig, setShowConfig] = useState(false);
  const [savingCfg, setSavingCfg] = useState(false);
  const [cfgMsg, setCfgMsg] = useState(null);

  const [liveEnabled, setLiveEnabled] = useState(false);
  const [azureEnabled, setAzureEnabled] = useState(true);
  const [azureRegion, setAzureRegion] = useState('eastus');
  const [awsEnabled, setAwsEnabled] = useState(false);
  const [awsRegion, setAwsRegion] = useState('us-east-1');
  const [awsAccessKey, setAwsAccessKey] = useState('');
  const [awsSecretKey, setAwsSecretKey] = useState('');
  const [gcpEnabled, setGcpEnabled] = useState(false);
  const [gcpRegion, setGcpRegion] = useState('us-central1');
  const [gcpApiKey, setGcpApiKey] = useState('');
  const [opencostEnabled, setOpencostEnabled] = useState(false);
  const [opencostUrl, setOpencostUrl] = useState('');
  const [opencostToken, setOpencostToken] = useState('');

  const loadReport = useCallback(async () => {
    setLoading(true);
    try {
      const res = await apiFetch('/api/v1/cost-radar');
      if (res.ok) {
        setReport(await res.json());
      } else {
        setReport(getFallbackCostReport());
      }
    } catch (err) {
      console.warn('Serving fallback cost radar data:', err);
      setReport(getFallbackCostReport());
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadReport();
    apiFetch('/api/v1/cost-radar/pricing/config')
      .then((res) => (res.ok ? res.json() : null))
      .then((cfg) => {
        if (!cfg) return;
        setLiveEnabled(Boolean(cfg.live_pricing_enabled));
        setAzureEnabled(Boolean(cfg.azure_live_enabled));
        setAzureRegion(cfg.azure_region || 'eastus');
        setAwsEnabled(Boolean(cfg.aws_live_enabled));
        setAwsRegion(cfg.aws_region || 'us-east-1');
        setAwsAccessKey(cfg.aws_access_key_id || '');
        setAwsSecretKey(cfg.masked_aws_secret_key || '');
        setGcpEnabled(Boolean(cfg.gcp_live_enabled));
        setGcpRegion(cfg.gcp_region || 'us-central1');
        setGcpApiKey(cfg.masked_gcp_billing_api_key || '');
        setOpencostEnabled(Boolean(cfg.opencost_enabled));
        setOpencostUrl(cfg.opencost_url || '');
        setOpencostToken(cfg.masked_opencost_token || '');
      })
      .catch(() => {});
  }, [loadReport]);

  const handleRefreshLiveRates = async () => {
    setRefreshing(true);
    try {
      const res = await apiFetch('/api/v1/cost-radar/pricing/refresh', { method: 'POST' });
      if (res.ok) {
        setReport(await res.json());
      }
    } catch (err) {
      console.warn('Live cloud pricing refresh failed:', err);
    } finally {
      setRefreshing(false);
    }
  };

  const handleSaveConfig = async (e) => {
    e.preventDefault();
    setSavingCfg(true);
    setCfgMsg(null);
    try {
      const res = await apiFetch('/api/v1/cost-radar/pricing/config', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          live_pricing_enabled: liveEnabled,
          azure_live_enabled: azureEnabled,
          azure_region: azureRegion.trim() || 'eastus',
          aws_live_enabled: awsEnabled,
          aws_region: awsRegion.trim() || 'us-east-1',
          aws_access_key_id: awsAccessKey.trim(),
          aws_secret_access_key:
            awsSecretKey.includes('...') || awsSecretKey.includes('••') ? null : awsSecretKey,
          gcp_live_enabled: gcpEnabled,
          gcp_region: gcpRegion.trim() || 'us-central1',
          gcp_billing_api_key:
            gcpApiKey.includes('...') || gcpApiKey.includes('••') ? null : gcpApiKey,
          opencost_enabled: opencostEnabled,
          opencost_url: opencostUrl.trim(),
          opencost_token:
            opencostToken.includes('...') || opencostToken.includes('••') ? null : opencostToken,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setCfgMsg({ ok: false, text: data.detail || 'Failed to save cloud pricing config.' });
      } else {
        if (data.masked_aws_secret_key) setAwsSecretKey(data.masked_aws_secret_key);
        if (data.masked_gcp_billing_api_key) setGcpApiKey(data.masked_gcp_billing_api_key);
        if (data.masked_opencost_token) setOpencostToken(data.masked_opencost_token);
        setCfgMsg({ ok: true, text: 'Cloud pricing configuration saved.' });
        loadReport();
      }
    } catch (err) {
      setCfgMsg({ ok: false, text: err.message });
    } finally {
      setSavingCfg(false);
    }
  };

  const catalog = report?.rate_catalog || {};
  const catalogEntries = ['opencost', 'aws', 'aks', 'gke']
    .filter((k) => Boolean(catalog[k]))
    .map((k) => ({ key: k, ...(catalog[k] || {}) }))
    .filter((e) => e.label);
  const orphanedPvcs = report?.orphaned_pvcs || [];
  const unmeasured = report?.unmeasured_namespaces || [];

  return (
    <Modal
      onClose={onClose}
      maxWidth="880px"
      ariaLabelledBy="cost-radar-modal-title"
      headerContent={(
        <div>
          <h2 id="cost-radar-modal-title" style={{ fontSize: 'var(--text-xl)', display: 'flex', alignItems: 'center', gap: '10px' }}>
            <DollarSign color="var(--color-amber-500)" size={24} />
            ZELQORA Cost Leak & Idle Resource Radar
          </h2>
          <p style={{ fontSize: 'var(--text-sm)', color: 'var(--text-muted)', marginTop: '4px' }}>
            Live AWS Price List, Azure Retail Prices & GCP Cloud Billing lookups with automatic FinOps right-sizing
          </p>
        </div>
      )}
      headerActions={(
        <>
          <button
            type="button"
            className="btn btn-secondary"
            style={{ padding: '6px 10px', fontSize: 'var(--text-xs)' }}
            onClick={() => setShowConfig((prev) => !prev)}
          >
            <Settings size={14} /> Cloud Pricing APIs
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            style={{ padding: '6px 10px', fontSize: 'var(--text-xs)' }}
            onClick={handleRefreshLiveRates}
            disabled={refreshing}
          >
            <RefreshCw size={14} /> {refreshing ? 'Refreshing...' : 'Refresh Live Rates'}
          </button>
        </>
      )}
    >

        {showConfig && (
          <form
            onSubmit={handleSaveConfig}
            style={{
              background: 'rgba(var(--rgb-slate-900), 0.9)',
              border: '1px solid rgba(var(--rgb-amber-500), 0.35)',
              borderRadius: 'var(--radius-lg)',
              padding: '14px 16px',
              marginBottom: '18px',
              display: 'grid',
              gridTemplateColumns: 'repeat(3, 1fr)',
              gap: '12px',
            }}
          >
            <div style={{ gridColumn: 'span 3', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <strong style={{ fontSize: 'var(--text-sm)', color: 'var(--color-amber-300)' }}>Live Cloud Pricing API Connectors</strong>
              <label style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: 'var(--text-xs)' }}>
                <input type="checkbox" checked={liveEnabled} onChange={(e) => setLiveEnabled(e.target.checked)} />
                <span>Enable Live Cloud Pricing Lookups (6h cache)</span>
              </label>
            </div>

            <div>
              <label style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: 'var(--text-xs)', marginBottom: '6px' }}>
                <input type="checkbox" checked={azureEnabled} onChange={(e) => setAzureEnabled(e.target.checked)} />
                <span>Azure Retail API (Keyless)</span>
              </label>
              <input
                type="text"
                className="form-input"
                placeholder="eastus"
                value={azureRegion}
                onChange={(e) => setAzureRegion(e.target.value)}
              />
            </div>

            <div>
              <label style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: 'var(--text-xs)', marginBottom: '6px' }}>
                <input type="checkbox" checked={awsEnabled} onChange={(e) => setAwsEnabled(e.target.checked)} />
                <span>AWS Price List API (SigV4)</span>
              </label>
              <input
                type="text"
                className="form-input"
                placeholder="us-east-1"
                value={awsRegion}
                onChange={(e) => setAwsRegion(e.target.value)}
                style={{ marginBottom: '6px' }}
              />
              <input
                type="text"
                className="form-input"
                placeholder="AWS Access Key ID"
                value={awsAccessKey}
                onChange={(e) => setAwsAccessKey(e.target.value)}
                style={{ marginBottom: '6px' }}
              />
              <input
                type="password"
                className="form-input"
                placeholder="AWS Secret Access Key"
                value={awsSecretKey}
                onChange={(e) => setAwsSecretKey(e.target.value)}
              />
            </div>

            <div>
              <label style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: 'var(--text-xs)', marginBottom: '6px' }}>
                <input type="checkbox" checked={gcpEnabled} onChange={(e) => setGcpEnabled(e.target.checked)} />
                <span>GCP Cloud Billing API</span>
              </label>
              <input
                type="text"
                className="form-input"
                placeholder="us-central1"
                value={gcpRegion}
                onChange={(e) => setGcpRegion(e.target.value)}
                style={{ marginBottom: '6px' }}
              />
              <input
                type="password"
                className="form-input"
                placeholder="GCP Billing API Key"
                value={gcpApiKey}
                onChange={(e) => setGcpApiKey(e.target.value)}
              />
            </div>

            <div style={{ gridColumn: 'span 3', borderTop: '1px solid rgba(var(--rgb-white), 0.08)', paddingTop: '10px', display: 'grid', gridTemplateColumns: '1fr 1.5fr 1fr', gap: '10px', alignItems: 'center' }}>
              <label style={{ display: 'flex', alignItems: 'center', gap: '6px', fontSize: 'var(--text-xs)' }}>
                <input type="checkbox" checked={opencostEnabled} onChange={(e) => setOpencostEnabled(e.target.checked)} />
                <span>OpenCost / Custom FinOps API</span>
              </label>
              <input
                type="url"
                className="form-input"
                placeholder="https://opencost.example.com/model/nodePricing"
                value={opencostUrl}
                onChange={(e) => setOpencostUrl(e.target.value)}
              />
              <input
                type="password"
                className="form-input"
                placeholder="OpenCost Bearer Token (Optional)"
                value={opencostToken}
                onChange={(e) => setOpencostToken(e.target.value)}
              />
            </div>

            <div style={{ gridColumn: 'span 3', display: 'flex', alignItems: 'center', gap: '10px' }}>
              <button type="submit" className="btn btn-primary" disabled={savingCfg}>
                {savingCfg ? 'Saving...' : 'Save Pricing Config'}
              </button>
              {cfgMsg && (
                <span style={{ fontSize: 'var(--text-xs)', color: cfgMsg.ok ? 'var(--color-emerald-400)' : 'var(--color-red-300)' }}>{cfgMsg.text}</span>
              )}
            </div>
          </form>
        )}

        {loading ? (
          <div className="zq-empty-cell">Scanning clusters for cost leaks...</div>
        ) : (
          <div>
            {/* Total Waste Card */}
            <div style={{
              background: 'rgba(var(--rgb-amber-500), 0.15)',
              border: '1px solid rgba(var(--rgb-amber-500), 0.3)',
              borderRadius: 'var(--radius-lg)',
              padding: '20px 24px',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              marginBottom: '16px'
            }}>
              <div>
                <span style={{ fontSize: 'var(--text-sm)', color: 'var(--text-secondary)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                  Total Estimated Cloud Waste
                </span>
                <div style={{ fontSize: 'var(--text-3xl)', fontWeight: 700, color: 'var(--color-amber-500)', fontFamily: 'var(--font-heading)' }}>
                  ${report.total_monthly_waste_usd} / month
                </div>
                <div style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', marginTop: '2px' }}>
                  Pricing Source: <code>{report.pricing_source || 'CLOUD_LIST_RATES'}</code>
                  {report.last_refreshed_at && (
                    <span> • Last refreshed: <code>{report.last_refreshed_at}</code></span>
                  )}
                </div>
              </div>
              <div style={{ textAlign: 'right' }}>
                <span className="badge badge-warning" style={{ fontSize: 'var(--text-base)' }}>
                  {report.total_leaks_found} Resource Leaks Detected
                </span>
              </div>
            </div>

            {/* Active Provider Rate Catalog */}
            {catalogEntries.length > 0 && (
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '10px', marginBottom: '18px' }}>
                {catalogEntries.map((entry) => {
                  const isLive = entry.source === 'LIVE_API';
                  return (
                    <div
                      key={entry.key}
                      style={{
                        background: 'rgba(var(--rgb-black), 0.28)',
                        border: '1px solid var(--border-color)',
                        borderRadius: 'var(--radius-sm)',
                        padding: '10px 12px',
                        fontSize: 'var(--text-xs)',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '4px' }}>
                        <strong>{entry.label}</strong>
                        <span style={{ color: isLive ? 'var(--color-emerald-400)' : 'var(--color-slate-400)', fontWeight: 700, fontSize: 'var(--text-2xs)' }}>
                          {isLive ? 'LIVE API' : 'LIST RATE'}
                        </span>
                      </div>
                      <div className="zq-text-muted">
                        ${entry.cpu_core_usd}/vCPU-mo · ${entry.mem_gb_usd}/GiB-mo
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {orphanedPvcs.length > 0 && (
              <div style={{ background: 'rgba(var(--rgb-red-500), 0.08)', border: '1px solid rgba(var(--rgb-red-500), 0.3)', borderRadius: 'var(--radius-sm)', padding: '12px 14px', marginBottom: '16px', fontSize: 'var(--text-xs)' }}>
                <strong style={{ color: 'var(--color-red-300)' }}>Orphaned PersistentVolumeClaims ({orphanedPvcs.length}):</strong>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', marginTop: '8px' }}>
                  {orphanedPvcs.map((pvc, idx) => (
                    <span key={idx} className="badge badge-critical" style={{ fontFamily: 'var(--font-mono)', fontSize: 'var(--text-2xs)' }}>
                      {pvc.cluster_name}: {pvc.namespace}/{pvc.name} ({pvc.capacity_gb}Gi • ${pvc.monthly_waste_usd}/mo)
                    </span>
                  ))}
                </div>
              </div>
            )}

            {unmeasured.length > 0 && (
              <div className="zq-banner zq-banner--info" data-testid="cost-unmeasured">
                {unmeasured.length} namespace{unmeasured.length === 1 ? '' : 's'} not checked for over-provisioning: their
                usage isn&apos;t measured. Install metrics-server in the cluster to include them.
              </div>
            )}

            {/* Leaks Table */}
            <table className="data-table">
              <thead>
                <tr>
                  <th>Resource Leak</th>
                  <th>Cluster</th>
                  <th>Monthly Waste</th>
                  <th>Recommendation & command</th>
                </tr>
              </thead>
              <tbody>
                {(report.leaks || []).map((leak) => (
                  <tr key={leak.id}>
                    <td>
                      <div style={{ fontWeight: 600, color: 'var(--color-slate-50)' }}>{leak.resource_name}</div>
                      <span style={{ fontSize: 'var(--text-xs)', color: 'var(--color-amber-500)' }}>{leak.resource_type}</span>
                    </td>
                    <td>{leak.cluster_name}</td>
                    <td style={{ color: 'var(--color-red-500)', fontWeight: 700 }}>${leak.monthly_waste_usd} / mo</td>
                    <td>
                      <div style={{ fontSize: 'var(--text-xs)', color: 'var(--text-secondary)', marginBottom: '4px' }}>
                        {leak.recommendation}
                      </div>
                      <code style={{ background: 'rgba(var(--rgb-black), 0.5)', padding: '4px 8px', borderRadius: 'var(--radius-sm)', fontSize: 'var(--text-xs)', color: 'var(--color-emerald-200)', display: 'block' }}>
                        {leak.kubectl_cleanup_cmd}
                      </code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
    </Modal>
  );
}

function getFallbackCostReport() {
  return {
    total_monthly_waste_usd: 0.0,
    total_leaks_found: 0,
    pricing_source: 'CLOUD_LIST_RATES',
    leaks: [],
  };
}
