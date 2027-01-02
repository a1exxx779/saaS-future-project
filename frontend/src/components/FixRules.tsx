import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent, MouseEvent, SyntheticEvent } from 'react';
import { apiFetch } from '../api/client';
import { useClusterLoad } from '../hooks/useClusterLoad';
import type { FleetCluster } from '../hooks/useClusters';
import { useView } from '../hooks/useView';
import type { TriggerToast } from '../hooks/useToast';
import type { UserResponse } from '../types/api';
import { formatTime } from '../utils/incidents';
import { describeAction } from '../utils/remediationStatus';
import { ClustersNotice } from './FleetListParts';
import Placeholder, { BoxShape } from './Placeholder';

export interface FixRulesProps {
  clusters: FleetCluster[];
  user: UserResponse | null;
  triggerToast?: TriggerToast;
}

/** A cluster's rules, as GET and PUT /api/v1/clusters/{id}/policy return them. */
interface Policy {
  mode: string;
  allowed_actions: string[];
  allowed_namespaces: string[];
  max_actions_per_hour: number;
  /** False until an admin saves rules: the others are then the server's defaults. */
  configured?: boolean;
  updated_at?: string | null;
}

/** The rules as they are typed. */
interface Draft {
  mode: string;
  actions: string[];
  namespaces: string;
  perHour: string;
}

const MODES = [
  { value: 'approve', label: 'Ask first', note: 'Every fix waits until somebody approves it, also one a person started.' },
  { value: 'auto', label: 'Run without asking', note: 'Fixes run at once. Running a job again and making a volume bigger always wait, and so do clearing finalizers, lower requests and runbooks that ZELQORA proposes.' },
  { value: 'off', label: 'No fixes', note: 'ZELQORA changes nothing on this cluster.' },
];

const ACTIONS = [
  { value: 'restart', note: 'Replaces every pod with a new copy of the same version.' },
  { value: 'scale_memory', note: 'For a container that was killed because it used too much.' },
  { value: 'rollback', note: 'When a new version made the workload fail.' },
  { value: 'delete', note: 'Its workload starts a new one.' },
  { value: 'clear_finalizers', note: 'For a pod that hangs while it is being deleted.' },
  { value: 'rerun_job', note: 'For a job that failed. Always waits for approval: some jobs must not run twice.' },
  { value: 'grow_volume', note: 'For a volume that is almost full. Always waits for approval: it can’t be made smaller again.' },
  { value: 'lower_requests', note: 'For an app that asks for more than any node has, or for much more than it uses (Costs page). Waits for approval when ZELQORA proposes it, and always when it is about costs.' },
  { value: 'coredns_reload', note: 'Affects name lookups in the whole cluster. Off by default.' },
  { value: 'scale_replicas', note: 'Only as a step of a runbook. Off by default.' },
];
const ALL_ACTIONS = ACTIONS.map((a) => a.value);

const draftOf = (policy: Policy): Draft => ({
  mode: policy.mode,
  actions: policy.allowed_actions?.includes('*') ? ALL_ACTIONS : policy.allowed_actions || [],
  namespaces: (policy.allowed_namespaces || []).join(', '),
  perHour: String(policy.max_actions_per_hour),
});

const namesIn = (text: string) => text.split(',').map((s) => s.trim()).filter(Boolean);

type Fold = 'actions' | 'limits';

/** Why the rules can't be saved as typed, and where. The server would replace an empty list with one that allows more. */
function problemWith(draft: Draft): { text: string; where: Fold } | null {
  const perHour = Number(draft.perHour);
  if (draft.actions.length === 0) return { where: 'actions', text: 'Choose at least one kind of fix. To allow none, choose “No fixes”.' };
  if (namesIn(draft.namespaces).length === 0) return { where: 'limits', text: 'Name at least one namespace, or enter * for all of them.' };
  if (!Number.isInteger(perHour) || perHour < 1 || perHour > 100) return { where: 'limits', text: 'The number of fixes in an hour must be between 1 and 100.' };
  return null;
}

/** The limits in a few words, for while they are folded. */
function limitsOf({ namespaces, perHour }: Draft): string {
  const names = namesIn(namespaces);
  const where = names.includes('*') ? ['every namespace except the system’s', ...names.filter((n) => n !== '*')].join(', ') : names.join(', ') || 'no namespace';
  return `${where}; at most ${perHour || '?'} in an hour`;
}

/** The cluster shown, in the address: a link and a reload keep it. */
const FIRST = { of: '' };

/** What ZELQORA may do on a cluster. Everybody reads the rules; admins change them. */
export default function FixRules({ clusters, user, triggerToast }: FixRulesProps) {
  const readOnly = Boolean(user && user.role !== 'admin');
  const idOf = (c: FleetCluster) => c.cluster_id || c.id || '';
  const known = useClusterLoad().loaded || clusters.length > 0;
  const [{ of: chosen }, choose] = useView(FIRST, { resets: null });
  const clusterId = clusters.some((c) => idOf(c) === chosen) ? chosen : clusters[0] ? idOf(clusters[0]) : '';
  // The rules of `clusterId`, once loaded. Until then nothing is shown or saved: the defaults, or another cluster's
  // rules, would read as this cluster's, and could be written over them.
  const [policy, setPolicy] = useState<Policy | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState('');
  const [problem, setProblem] = useState('');
  const [saving, setSaving] = useState(false);
  const [open, setOpen] = useState<Record<Fold, boolean>>({ actions: false, limits: false });
  const shown = useRef('');

  const load = useCallback(async (id: string) => {
    shown.current = id;
    setPolicy(null);
    setDraft(null);
    setError('');
    setProblem('');
    if (!id) return;
    try {
      const res = await apiFetch(`/api/v1/clusters/${encodeURIComponent(id)}/policy`);
      const data = await res.json().catch(() => null);
      if (shown.current !== id) return; // another cluster was chosen meanwhile
      if (!res.ok || !data?.mode) {
        setError(`Couldn't load this cluster's rules: ${data?.detail || `the server answered ${res.status}`}.`);
        return;
      }
      setPolicy(data);
      setDraft(draftOf(data));
    } catch {
      if (shown.current === id) setError("Couldn't load this cluster's rules: the server can't be reached.");
    }
  }, []);

  useEffect(() => {
    load(clusterId);
    return () => { shown.current = ''; };
  }, [clusterId, load]);

  const change = (part: Partial<Draft>) => {
    setProblem('');
    setDraft((prev) => prev && { ...prev, ...part });
  };
  const toggle = (action: string) => {
    if (!draft) return;
    change({ actions: draft.actions.includes(action) ? draft.actions.filter((a) => a !== action) : [...draft.actions, action] });
  };

  const folds = (fold: Fold) => (event: SyntheticEvent<HTMLDetailsElement>) => {
    const isOpen = event.currentTarget.open;
    setOpen((prev) => ({ ...prev, [fold]: isOpen }));
  };
  // The browser reports a fold (onToggle) a moment after the press. Said here at once, a Save right after closing one
  // knows it is closed, and can open it.
  const press = (fold: Fold) => (event: MouseEvent) => {
    event.preventDefault();
    setOpen((prev) => ({ ...prev, [fold]: !prev[fold] }));
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (!draft || readOnly || saving) return;
    const wrong = problemWith(draft);
    setProblem(wrong?.text || '');
    if (wrong) {
      setOpen((prev) => ({ ...prev, [wrong.where]: true })); // what has to change is in view
      return;
    }
    const id = clusterId;
    setSaving(true);
    try {
      const res = await apiFetch(`/api/v1/clusters/${encodeURIComponent(id)}/policy`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          mode: draft.mode,
          allowed_actions: draft.actions,
          allowed_namespaces: namesIn(draft.namespaces),
          max_actions_per_hour: Number(draft.perHour),
        }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data) throw new Error(data?.detail || `the server answered ${res.status}`);
      triggerToast?.('The rules were saved.', 'success');
      if (shown.current !== id) return;
      setPolicy(data);
      setDraft(draftOf(data));
    } catch (err) {
      const why = `The rules were not saved: ${err instanceof TypeError ? "the server can't be reached" : err instanceof Error ? err.message : err}`;
      triggerToast?.(why, 'error');
      if (shown.current === id) setProblem(why);
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="zq-page-card" aria-labelledby="fix-rules-title">
      <h2 id="fix-rules-title" className="zq-page-title">What ZELQORA may do</h2>
      <p className="zq-section-note">For the fixes ZELQORA proposes and for those people start.</p>

      {!known ? <ClustersNotice /> : clusters.length === 0 ? <p className="zq-empty-cell">Connect a cluster to set its rules.</p> : (
        <form className="zq-rules" onSubmit={save} noValidate>
          <label className="zq-field zq-rules-short">
            Cluster
            <select className="form-input" value={clusterId} onChange={(e) => choose({ of: e.target.value })} disabled={saving}>
              {clusters.map((c) => <option key={idOf(c)} value={idOf(c)}>{c.name}</option>)}
            </select>
          </label>

          {error && (
            <div className="zq-approvals-error" role="alert">
              <span>{error}</span>
              <button type="button" className="btn btn-secondary" onClick={() => load(clusterId)}>Try again</button>
            </div>
          )}
          {!draft && !error && <Placeholder text="Loading the rules…"><BoxShape tall /></Placeholder>}

          {draft && policy && (
            <>
              <p className="zq-section-note">
                {policy.configured === false
                  ? 'No rules were saved for this cluster yet. Until then, a fix a person starts runs directly, except running a job again and making a volume bigger, and one ZELQORA proposes waits for approval. Below is what ZELQORA suggests.'
                  : policy.updated_at ? `Last changed ${formatTime(policy.updated_at)}.` : ''}
              </p>

              <fieldset className="zq-fieldset" disabled={readOnly || saving}>
                <legend>Before a fix runs</legend>
                <div className="zq-rules-choices">
                  {MODES.map((mode) => (
                    <label key={mode.value} className={`zq-check zq-rules-choice ${draft.mode === mode.value ? 'is-chosen' : ''}`}>
                      <input
                        type="radio" name="fix-mode" value={mode.value} checked={draft.mode === mode.value}
                        aria-label={mode.label} aria-describedby={`fix-mode-${mode.value}`}
                        onChange={() => change({ mode: mode.value })}
                      />
                      <span><strong>{mode.label}</strong><span id={`fix-mode-${mode.value}`}>{mode.note}</span></span>
                    </label>
                  ))}
                </div>
              </fieldset>

              <details className="zq-inc-more" open={open.actions} onToggle={folds('actions')}>
                <summary onClick={press('actions')}>Allowed fixes: {draft.actions.length} of {ACTIONS.length}</summary>
                <fieldset className="zq-fieldset" aria-label="Allowed fixes" disabled={readOnly || saving}>
                  <div className="zq-rules-choices">
                    {ACTIONS.map(({ value, note }) => (
                      <label key={value} className="zq-check zq-rules-choice">
                        <input
                          type="checkbox" checked={draft.actions.includes(value)}
                          aria-label={describeAction(value)} aria-describedby={`fix-action-${value}`}
                          onChange={() => toggle(value)}
                        />
                        <span><strong>{describeAction(value)}</strong><span id={`fix-action-${value}`}>{note}</span></span>
                      </label>
                    ))}
                  </div>
                </fieldset>
              </details>

              <details className="zq-inc-more" open={open.limits} onToggle={folds('limits')}>
                <summary onClick={press('limits')}>Limits: {limitsOf(draft)}</summary>
                <fieldset className="zq-fieldset zq-rules-limits" aria-label="Limits" disabled={readOnly || saving}>
                  <div className="zq-field">
                    <label htmlFor="fix-namespaces">Namespaces</label>
                    <input
                      id="fix-namespaces" type="text" className="form-input" value={draft.namespaces} aria-describedby="fix-namespaces-note"
                      onChange={(e) => change({ namespaces: e.target.value })}
                    />
                    <span id="fix-namespaces-note">
                      Separate them with commas. * is all of them, except kube-system, kube-public and kube-node-lease: name those to include them.
                    </span>
                  </div>
                  <div className="zq-field">
                    <label htmlFor="fix-per-hour">Most fixes in an hour</label>
                    <input
                      id="fix-per-hour" type="number" min={1} max={100} className="form-input" value={draft.perHour} aria-describedby="fix-per-hour-note"
                      onChange={(e) => change({ perHour: e.target.value })}
                    />
                    <span id="fix-per-hour-note">On this cluster, from 1 to 100.</span>
                  </div>
                </fieldset>
              </details>
            </>
          )}

          {problem && <p className="zq-form-error" role="alert">{problem}</p>}
          {readOnly ? <p className="zq-section-note">Only an admin can change these rules.</p> : (
            <button type="submit" className="btn btn-primary zq-rules-save" disabled={!draft || saving}>{saving ? 'Saving…' : 'Save the rules'}</button>
          )}
        </form>
      )}
    </section>
  );
}
