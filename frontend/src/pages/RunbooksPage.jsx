import React, { useCallback, useEffect, useState } from 'react';
import { ArrowDown, ArrowUp, BookOpen, Pencil, Play, Plus, Trash2, X } from 'lucide-react';
import { apiFetch } from '../api/client';

// Server-side checks decide (viewer < operator < admin); the role only hides buttons that would be refused.
const ROLE_LEVELS = { viewer: 0, operator: 1, admin: 2 };

// How the editor names each step type. The server sends the types and their parameters; an unknown type shows as is.
const STEP_LABELS = {
  restart: 'Restart the workload',
  rollback: 'Roll back to the previous revision',
  scale_memory: 'Raise the memory limit',
  scale_replicas: 'Scale to a number of copies',
  delete_pod: 'Delete the pod',
  wait: 'Wait',
  check_healthy: 'Check the workload is healthy',
};
const CHANGE_STEPS = new Set(['restart', 'rollback', 'scale_memory', 'scale_replicas', 'delete_pod']);
const MEMORY_LIMIT = /^[1-9][0-9]{1,5}Mi$/;
const DEFAULT_LIMITS = { max_steps: 10, replicas: [1, 50], wait_seconds: [5, 600], max_total_wait_seconds: 1800 };

async function errorDetail(res, fallback) {
  const data = await res.json().catch(() => ({}));
  if (typeof data.detail === 'string') return data.detail;
  if (Array.isArray(data.detail) && data.detail[0]?.msg) return data.detail[0].msg;
  return fallback;
}

/** A step as the editor holds it: every parameter as text, so a half-typed number stays editable. */
function toDraft(step) {
  return {
    type: step.type,
    replicas: step.replicas != null ? String(step.replicas) : '',
    seconds: step.seconds != null ? String(step.seconds) : '',
    memory_limit: step.memory_limit || '',
  };
}

function newStep(type, limits) {
  if (type === 'scale_replicas') return { ...toDraft({ type }), replicas: '2' };
  if (type === 'wait') return { ...toDraft({ type }), seconds: String(Math.max(30, limits.wait_seconds[0])) };
  return toDraft({ type });
}

const wholeNumber = (text) => (/^\d+$/.test(text.trim()) ? Number(text.trim()) : NaN);

/**
 * The steps the server gets, or the first problem in words. The server checks them again (and the agent once more):
 * this only says what is wrong before saving.
 */
export function buildSteps(drafts, limits = DEFAULT_LIMITS) {
  if (drafts.length === 0) return { error: 'Add at least one step.' };
  if (drafts.length > limits.max_steps) return { error: `A runbook has at most ${limits.max_steps} steps.` };
  const steps = [];
  let totalWait = 0;
  for (let i = 0; i < drafts.length; i += 1) {
    const d = drafts[i];
    const where = `Step ${i + 1}`;
    if (d.type === 'scale_replicas') {
      const n = wholeNumber(d.replicas);
      const [lo, hi] = limits.replicas;
      if (!(n >= lo && n <= hi)) return { error: `${where}: the number of copies is a whole number from ${lo} to ${hi}.` };
      steps.push({ type: d.type, replicas: n });
    } else if (d.type === 'wait') {
      const s = wholeNumber(d.seconds);
      const [lo, hi] = limits.wait_seconds;
      if (!(s >= lo && s <= hi)) return { error: `${where}: the wait is a whole number of seconds from ${lo} to ${hi}.` };
      totalWait += s;
      steps.push({ type: d.type, seconds: s });
    } else if (d.type === 'scale_memory') {
      const limit = d.memory_limit.trim();
      if (limit && !MEMORY_LIMIT.test(limit)) return { error: `${where}: the memory limit is in Mi, for example 512Mi.` };
      steps.push(limit ? { type: d.type, memory_limit: limit } : { type: d.type });
    } else {
      steps.push({ type: d.type });
    }
  }
  if (totalWait > limits.max_total_wait_seconds) {
    return { error: `The waits add up to ${totalWait} s; at most ${limits.max_total_wait_seconds} s.` };
  }
  if (!steps.some((s) => CHANGE_STEPS.has(s.type))) {
    return { error: 'A runbook needs at least one step that changes something: waits and checks alone do nothing.' };
  }
  return { steps };
}

const emptyEditor = () => ({ id: null, name: '', description: '', steps: [toDraft({ type: 'restart' })], triggers: [] });

/**
 * Runbooks (v4 item 20): an organization's own fixes made of steps from a fixed set. Admins define them and link
 * them to error types; operators run them on a pod. Every run goes through the cluster's policy and, when it asks
 * for it, waits for approval like any fix; a runbook proposed for a linked error type always waits.
 *
 * @param {{
 *   clusters?: Array<{ cluster_id: string, name?: string }>,
 *   user?: { role?: string } | null,
 *   triggerToast?: (...args: any[]) => any,
 * }} props
 */
export default function RunbooksPage({ clusters = [], user = null, triggerToast }) {
  const roleLevel = ROLE_LEVELS[String(user?.role || 'viewer').toLowerCase()] ?? 0;
  const canEdit = roleLevel >= ROLE_LEVELS.admin;
  const canRun = roleLevel >= ROLE_LEVELS.operator;

  const [runbooks, setRunbooks] = useState([]);
  const [stepTypes, setStepTypes] = useState([]);
  const [triggerKinds, setTriggerKinds] = useState([]);
  const [limits, setLimits] = useState(DEFAULT_LIMITS);
  const [minAgent, setMinAgent] = useState('');
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [editor, setEditor] = useState(null);
  const [editorError, setEditorError] = useState('');
  const [saving, setSaving] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState(null);
  const [runForm, setRunForm] = useState(null); // { runbook, cluster_id, namespace, pod_name }
  const [running, setRunning] = useState(false);

  const toast = useCallback((msg, type) => { if (triggerToast) triggerToast(msg, type); }, [triggerToast]);

  const load = useCallback(async () => {
    try {
      const res = await apiFetch('/api/v1/runbooks');
      if (!res.ok) {
        setLoadError(await errorDetail(res, 'Could not load runbooks.'));
        return;
      }
      const data = await res.json();
      setRunbooks(Array.isArray(data.runbooks) ? data.runbooks : []);
      setStepTypes(Array.isArray(data.step_types) ? data.step_types.map((s) => s.type) : []);
      setTriggerKinds(Array.isArray(data.trigger_kinds) ? data.trigger_kinds : []);
      if (data.limits) setLimits({ ...DEFAULT_LIMITS, ...data.limits });
      setMinAgent(data.min_agent_version || '');
      setLoadError('');
    } catch {
      setLoadError('Could not load runbooks.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const triggerLabel = (kind) => triggerKinds.find((k) => k.kind === kind)?.label || kind;
  // Which runbook already has an error type, so the editor can say so before the server refuses it.
  const linkedElsewhere = (kind) => runbooks.find((rb) => rb.id !== editor?.id && (rb.triggers || []).includes(kind));

  // ------------------------------------------------------------------ the editor

  const openCreate = () => {
    setEditorError('');
    setRunForm(null);
    setEditor(emptyEditor());
  };

  const openEdit = (rb) => {
    setEditorError('');
    setRunForm(null);
    setEditor({
      id: rb.id,
      // The version this edit starts from: the server refuses the save (409) if someone saved a newer one meanwhile.
      version: rb.version ?? null,
      name: rb.name,
      description: rb.description || '',
      steps: (rb.steps || []).map(toDraft),
      triggers: rb.triggers || [],
    });
  };

  const setEditorField = (key, value) => setEditor((e) => ({ ...e, [key]: value }));
  const setStep = (index, patch) => setEditor((e) => ({
    ...e,
    steps: e.steps.map((s, i) => (i === index ? { ...s, ...patch } : s)),
  }));
  const changeStepType = (index, type) => setEditor((e) => ({
    ...e,
    steps: e.steps.map((s, i) => (i === index ? newStep(type, limits) : s)),
  }));
  const moveStep = (index, delta) => setEditor((e) => {
    const steps = [...e.steps];
    const target = index + delta;
    if (target < 0 || target >= steps.length) return e;
    [steps[index], steps[target]] = [steps[target], steps[index]];
    return { ...e, steps };
  });
  const removeStep = (index) => setEditor((e) => ({ ...e, steps: e.steps.filter((_, i) => i !== index) }));
  const addStep = () => setEditor((e) => ({ ...e, steps: [...e.steps, newStep('check_healthy', limits)] }));
  const toggleTrigger = (kind) => setEditor((e) => ({
    ...e,
    triggers: e.triggers.includes(kind) ? e.triggers.filter((t) => t !== kind) : [...e.triggers, kind],
  }));

  const handleSave = async (event) => {
    event.preventDefault();
    if (!editor.name.trim()) {
      setEditorError('Give the runbook a name.');
      return;
    }
    const built = buildSteps(editor.steps, limits);
    if (built.error) {
      setEditorError(built.error);
      return;
    }
    setSaving(true);
    setEditorError('');
    try {
      const res = await apiFetch(editor.id ? `/api/v1/runbooks/${editor.id}` : '/api/v1/runbooks', {
        method: editor.id ? 'PUT' : 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: editor.name.trim(),
          description: editor.description.trim() || null,
          steps: built.steps,
          triggers: editor.triggers,
          ...(editor.id && editor.version ? { version: editor.version } : {}),
        }),
      });
      if (!res.ok) {
        setEditorError(await errorDetail(res, 'Could not save the runbook.'));
        return;
      }
      const saved = await res.json();
      toast(editor.id ? `Runbook saved (version ${saved.version}).` : 'Runbook created.', 'success');
      setEditor(null);
      await load();
    } catch {
      setEditorError('Could not save the runbook.');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (rb) => {
    setConfirmDeleteId(null);
    try {
      const res = await apiFetch(`/api/v1/runbooks/${rb.id}`, { method: 'DELETE' });
      if (!res.ok) {
        toast(await errorDetail(res, 'Could not delete the runbook.'), 'error');
        return;
      }
      toast(`Runbook "${rb.name}" deleted.`, 'success');
      if (editor?.id === rb.id) setEditor(null);
      if (runForm?.runbook.id === rb.id) setRunForm(null);
      await load();
    } catch {
      toast('Could not delete the runbook.', 'error');
    }
  };

  // ------------------------------------------------------------------ running one

  const openRun = (rb) => {
    setEditor(null);
    setRunForm({ runbook: rb, cluster_id: clusters[0]?.cluster_id || '', namespace: 'default', pod_name: '' });
  };

  const setRunField = (key, value) => setRunForm((f) => ({ ...f, [key]: value }));

  const handleRun = async (event) => {
    event.preventDefault();
    if (!runForm.cluster_id || !runForm.pod_name.trim()) {
      toast('Choose a cluster and name the pod to run the runbook for.', 'error');
      return;
    }
    setRunning(true);
    try {
      const res = await apiFetch(`/api/v1/runbooks/${runForm.runbook.id}/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          cluster_id: runForm.cluster_id,
          namespace: runForm.namespace.trim() || 'default',
          pod_name: runForm.pod_name.trim(),
        }),
      });
      if (!res.ok) {
        toast(await errorDetail(res, 'The runbook could not be started.'), 'error');
        return;
      }
      const data = await res.json();
      toast(
        data.status === 'PENDING_APPROVAL'
          ? `"${runForm.runbook.name}" is waiting for approval on the Approvals page.`
          : `"${runForm.runbook.name}" was sent to the agent; it runs with the agent's next report.`,
        'success',
      );
      setRunForm(null);
    } catch {
      toast('The runbook could not be started.', 'error');
    } finally {
      setRunning(false);
    }
  };

  // ------------------------------------------------------------------ the page

  const renderStepParams = (step, index) => {
    if (step.type === 'scale_replicas') {
      return (
        <label className="zq-runbook-param">
          <span>Copies</span>
          <input
            className="form-input"
            type="number"
            min={limits.replicas[0]}
            max={limits.replicas[1]}
            value={step.replicas}
            onChange={(e) => setStep(index, { replicas: e.target.value })}
            aria-label={`Step ${index + 1}: copies`}
          />
        </label>
      );
    }
    if (step.type === 'wait') {
      return (
        <label className="zq-runbook-param">
          <span>Seconds</span>
          <input
            className="form-input"
            type="number"
            min={limits.wait_seconds[0]}
            max={limits.wait_seconds[1]}
            value={step.seconds}
            onChange={(e) => setStep(index, { seconds: e.target.value })}
            aria-label={`Step ${index + 1}: seconds`}
          />
        </label>
      );
    }
    if (step.type === 'scale_memory') {
      return (
        <label className="zq-runbook-param">
          <span>At least</span>
          <input
            className="form-input"
            value={step.memory_limit}
            placeholder="optional, e.g. 512Mi"
            onChange={(e) => setStep(index, { memory_limit: e.target.value })}
            aria-label={`Step ${index + 1}: memory limit`}
          />
        </label>
      );
    }
    return null;
  };

  const renderEditor = () => (
    <form className="zq-alertdest-form" onSubmit={handleSave} noValidate aria-label={editor.id ? 'Edit runbook' : 'New runbook'}>
      <div className="zq-alertdest-grid">
        <div>
          <label className="form-label" htmlFor="runbook-name">Name</label>
          <input
            id="runbook-name"
            className="form-input"
            value={editor.name}
            maxLength={80}
            onChange={(e) => setEditorField('name', e.target.value)}
          />
        </div>
        <div className="zq-alertdest-wide">
          <label className="form-label" htmlFor="runbook-description">Description</label>
          <input
            id="runbook-description"
            className="form-input"
            value={editor.description}
            maxLength={500}
            placeholder="What it is for, when to use it"
            onChange={(e) => setEditorField('description', e.target.value)}
          />
        </div>
      </div>

      <fieldset className="zq-runbook-fieldset">
        <legend className="form-label">Steps, run in order</legend>
        <ol className="zq-runbook-steps" aria-label="Runbook steps">
          {editor.steps.map((step, index) => (
            <li key={index} className="zq-runbook-step">
              <span className="zq-runbook-step-num">{index + 1}</span>
              <select
                className="form-input zq-runbook-step-type"
                value={step.type}
                onChange={(e) => changeStepType(index, e.target.value)}
                aria-label={`Step ${index + 1}: type`}
              >
                {stepTypes.map((type) => (
                  <option key={type} value={type}>{STEP_LABELS[type] || type}</option>
                ))}
              </select>
              {renderStepParams(step, index)}
              <div className="zq-runbook-step-actions">
                <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={() => moveStep(index, -1)}
                  disabled={index === 0} aria-label={`Move step ${index + 1} up`}>
                  <ArrowUp size={13} />
                </button>
                <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={() => moveStep(index, 1)}
                  disabled={index === editor.steps.length - 1} aria-label={`Move step ${index + 1} down`}>
                  <ArrowDown size={13} />
                </button>
                <button type="button" className="btn btn-secondary zq-alertdest-btn-sm zq-alertdest-danger"
                  onClick={() => removeStep(index)} aria-label={`Remove step ${index + 1}`}>
                  <X size={13} />
                </button>
              </div>
            </li>
          ))}
        </ol>
        <div className="zq-alertdest-actions">
          <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={addStep}
            disabled={editor.steps.length >= limits.max_steps}>
            <Plus size={13} /> Add a step
          </button>
          <span className="zq-alertdest-muted">
            At most {limits.max_steps} steps and {limits.max_total_wait_seconds / 60} minutes of waiting. The run stops at the first step that fails.
          </span>
        </div>
      </fieldset>

      <fieldset className="zq-alertdest-fieldset">
        <legend className="form-label">Propose it for these errors</legend>
        {triggerKinds.map(({ kind, label }) => {
          const other = linkedElsewhere(kind);
          return (
            <label key={kind} className="zq-alertdest-check">
              <input type="checkbox" checked={editor.triggers.includes(kind)} onChange={() => toggleTrigger(kind)} />
              {label}
              {other && <span className="zq-alertdest-muted">(now: {other.name})</span>}
            </label>
          );
        })}
        <p className="zq-alertdest-muted zq-alertdest-wide">
          When one of these is diagnosed, this runbook is proposed instead of the built-in fix, and always waits for
          approval. Each error type can be linked to one runbook.
        </p>
      </fieldset>

      {editorError && <p className="zq-alertdest-bad" role="alert">{editorError}</p>}
      <div className="zq-alertdest-actions">
        <button type="submit" className="btn btn-primary" disabled={saving}>
          {saving ? 'Saving…' : editor.id ? 'Save as a new version' : 'Create runbook'}
        </button>
        <button type="button" className="btn btn-secondary" onClick={() => { setEditor(null); setEditorError(''); }} disabled={saving}>
          Cancel
        </button>
      </div>
    </form>
  );

  const renderRunForm = () => (
    <form className="zq-alertdest-form" onSubmit={handleRun} aria-label={`Run ${runForm.runbook.name}`}>
      <p className="zq-alertdest-sub">
        Run <strong>{runForm.runbook.name}</strong> (version {runForm.runbook.version}) on a pod&apos;s workload. The
        cluster&apos;s policy decides whether it starts at once or waits for approval.
      </p>
      {clusters.length === 0 ? (
        <p className="zq-alertdest-muted">No clusters are connected yet.</p>
      ) : (
        <div className="zq-alertdest-grid">
          <div>
            <label className="form-label" htmlFor="runbook-run-cluster">Cluster</label>
            <select id="runbook-run-cluster" className="form-input" value={runForm.cluster_id}
              onChange={(e) => setRunField('cluster_id', e.target.value)}>
              {clusters.map((c) => <option key={c.cluster_id} value={c.cluster_id}>{c.name || c.cluster_id}</option>)}
            </select>
          </div>
          <div>
            <label className="form-label" htmlFor="runbook-run-namespace">Namespace</label>
            <input id="runbook-run-namespace" className="form-input" value={runForm.namespace} maxLength={253}
              onChange={(e) => setRunField('namespace', e.target.value)} />
          </div>
          <div>
            <label className="form-label" htmlFor="runbook-run-pod">Pod</label>
            <input id="runbook-run-pod" className="form-input" value={runForm.pod_name} maxLength={253}
              placeholder="web-7d9f8b6c5d-abcde" onChange={(e) => setRunField('pod_name', e.target.value)} />
          </div>
        </div>
      )}
      <div className="zq-alertdest-actions">
        <button type="submit" className="btn btn-primary" disabled={running || clusters.length === 0}>
          <Play size={14} /> {running ? 'Starting…' : 'Run'}
        </button>
        <button type="button" className="btn btn-secondary" onClick={() => setRunForm(null)} disabled={running}>
          Cancel
        </button>
      </div>
    </form>
  );

  return (
    <section className="zq-alertdest" aria-labelledby="zq-runbooks-title">
      <div className="zq-alertdest-head">
        <div>
          <h3 id="zq-runbooks-title" className="zq-alertdest-title">
            <BookOpen size={18} /> Runbooks
          </h3>
          <p className="zq-alertdest-sub">
            Your own fixes, made of steps from a fixed set. A run goes through the cluster&apos;s policy, approval and
            signing like any fix, and the agent checks each change before the next step.
            {minAgent && ` Runbooks need agent ${minAgent} or later.`}
          </p>
        </div>
        {canEdit && !editor && (
          <button type="button" className="btn btn-primary" onClick={openCreate}>
            <Plus size={14} /> New runbook
          </button>
        )}
      </div>

      {!canEdit && <p className="zq-alertdest-muted">Only an organization admin can add, change or delete runbooks.</p>}
      {editor && renderEditor()}
      {runForm && renderRunForm()}
      {loadError && <p className="zq-alertdest-bad" role="alert">{loadError}</p>}

      {loading ? (
        <p className="zq-alertdest-muted">Loading runbooks…</p>
      ) : runbooks.length === 0 && !loadError ? (
        <p className="zq-alertdest-muted">No runbooks yet.{canEdit ? ' Create one to define your own fix.' : ''}</p>
      ) : runbooks.length > 0 && (
        <div className="zq-table-shell">
          <table className="data-table zq-alertdest-table">
            <thead>
              <tr>
                <th scope="col">Runbook</th>
                <th scope="col">Steps</th>
                <th scope="col">Proposed for</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              {runbooks.map((rb) => (
                <tr key={rb.id} data-testid={`runbook-${rb.id}`}>
                  <td>
                    <strong>{rb.name}</strong>
                    <span className="badge zq-alertdest-badge">v{rb.version}</span>
                    {rb.description && <div className="zq-alertdest-muted">{rb.description}</div>}
                  </td>
                  <td>
                    <ol className="zq-runbook-summary">
                      {(rb.step_texts || []).map((text, i) => (
                        <li key={i}>{text}</li>
                      ))}
                    </ol>
                  </td>
                  <td>
                    {(rb.triggers || []).length === 0
                      ? <span className="zq-alertdest-muted">Run by hand only</span>
                      : (
                        <ul className="zq-runbook-triggers">
                          {rb.triggers.map((kind) => <li key={kind}>{triggerLabel(kind)}</li>)}
                        </ul>
                      )}
                  </td>
                  <td>
                    <div className="zq-alertdest-actions">
                      {canRun && (
                        <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={() => openRun(rb)}>
                          <Play size={13} /> Run
                        </button>
                      )}
                      {canEdit && (
                        <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={() => openEdit(rb)}>
                          <Pencil size={13} /> Edit
                        </button>
                      )}
                      {canEdit && (confirmDeleteId === rb.id ? (
                        <>
                          <button type="button" className="btn btn-secondary zq-alertdest-btn-sm zq-alertdest-danger" onClick={() => handleDelete(rb)}>
                            Delete {rb.name}?
                          </button>
                          <button type="button" className="btn btn-secondary zq-alertdest-btn-sm" onClick={() => setConfirmDeleteId(null)}>
                            Keep
                          </button>
                        </>
                      ) : (
                        <button type="button" className="btn btn-secondary zq-alertdest-btn-sm zq-alertdest-danger"
                          onClick={() => setConfirmDeleteId(rb.id)} aria-label={`Delete ${rb.name}`}>
                          <Trash2 size={13} />
                        </button>
                      ))}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
