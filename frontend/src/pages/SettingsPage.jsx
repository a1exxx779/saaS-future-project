import React from 'react';
import { Settings, Key, Trash2, Shield } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function SettingsPage({
  retentionDays,
  setRetentionDays,
  handlePurgeMetrics,
  triggerToast
}) {
  return (
    <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border-color)', borderRadius: '16px', padding: '32px' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginBottom: '20px' }}>
        <Settings size={24} color="var(--accent-blue)" />
        <div>
          <h3 style={{ fontSize: '1.3rem' }}>Organization & Telemetry Settings</h3>
          <p style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>Manage Agent Authentication Tokens & Retention Policies</p>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 1fr', gap: '24px' }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
          {/* Agent Secret Token Box */}
          <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '20px' }}>
            <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#FFFFFF', marginBottom: '6px', display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Key size={16} color="var(--accent-purple)" />
              Agent Telemetry Secret Token (`X-Zelqora-Agent-Token`)
            </div>
            <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '12px' }}>
              Pass this token in HTTP headers when sending private telemetry pushes to `POST /api/v1/telemetry/push`.
            </p>
            <div style={{ display: 'flex', gap: '10px' }}>
              <input 
                type="text" 
                readOnly 
                value="zelqora-agent-secret-token-v1" 
                style={{ flex: 1, padding: '8px 12px', background: '#0F172A', border: '1px solid var(--border-color)', color: '#A7F3D0', fontFamily: 'monospace', borderRadius: '8px', fontSize: '0.85rem' }} 
              />
              <button className="btn btn-secondary" onClick={() => { soundFx.playClick(); navigator.clipboard.writeText("zelqora-agent-secret-token-v1"); if (triggerToast) triggerToast("Agent Secret Token copied!", "success"); }}>
                Copy
              </button>
            </div>
          </div>

          {/* Data Retention & Purge Policy */}
          <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '20px' }}>
            <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#FFFFFF', marginBottom: '6px', display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Trash2 size={16} color="#EF4444" />
              Metrics Retention & Database Cleanup
            </div>
            <p style={{ fontSize: '0.78rem', color: 'var(--text-muted)', marginBottom: '12px' }}>
              Prune raw metric timeseries entries older than retention limit.
            </p>
            <div style={{ display: 'flex', gap: '12px', alignItems: 'center' }}>
              <select 
                value={retentionDays} 
                onChange={(e) => setRetentionDays(Number(e.target.value))}
                style={{ padding: '8px 12px', background: '#0F172A', border: '1px solid var(--border-color)', color: '#FFFFFF', borderRadius: '8px', fontSize: '0.85rem' }}
              >
                <option value={7}>Retain 7 Days</option>
                <option value={14}>Retain 14 Days</option>
                <option value={30}>Retain 30 Days</option>
              </select>
              <button className="btn btn-secondary" onClick={handlePurgeMetrics} style={{ borderColor: 'rgba(239, 68, 68, 0.4)', color: '#FCA5A5' }}>
                Purge Stale Metrics
              </button>
            </div>
          </div>
        </div>

        {/* Organization Info Box */}
        <div style={{ background: 'rgba(0,0,0,0.3)', border: '1px solid var(--border-color)', borderRadius: '12px', padding: '20px' }}>
          <div style={{ fontSize: '0.9rem', fontWeight: 700, color: '#FFFFFF', marginBottom: '14px', display: 'flex', alignItems: 'center', gap: '8px' }}>
            <Shield size={16} color="var(--accent-cyan)" />
            Organization Security & Owner
          </div>
          <div style={{ fontSize: '0.82rem', color: 'var(--text-secondary)', display: 'flex', flexDirection: 'column', gap: '10px' }}>
            <div><strong>Organization:</strong> Fleet DevOps Corp</div>
            <div><strong>Account Owner:</strong> Alex DevOps</div>
            <div><strong>Subscription:</strong> ZELQORA Enterprise Fleet Tier</div>
            <div><strong>Engine Version:</strong> v1.0.0 (API OpenAPI 3.0)</div>
          </div>
        </div>
      </div>
    </div>
  );
}
