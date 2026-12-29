import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { ArrowDown, ArrowUp, Plus, X } from 'lucide-react';
import { request } from '../api/request';
import { messageOf } from '../utils/incidents';
import { buildSteps, newStep, toDraft } from '../utils/runbooks';
import type { ReadyMadeRunbook, Runbook, RunbookLimits, StepDraft } from '../utils/runbooks';

/** How the editor names each step type. The server sends the types; one it doesn't know shows as it is. */
const STEPS: Record<string, string> = {
  restart: 'Restart the workload',
  rollback: 'Roll back to the previous version',
  scale_memory: 'Raise the memory limit',
  scale_replicas: 'Scale to a number of copies',
  delete_pod: 'Delete the pod',
  wait: 'Wait',
  check_healthy: 'Check the workload is healthy',
};

export interface RunbookEditorProps {
  /** The one to change; null for a new one. */
  runbook: Runbook | null;
  /** What a new one starts from. */
  from?: ReadyMadeRunbook;
  /** All of them: an error can be linked to one only. */
  runbooks: Runbook[];
  stepTypes: string[];
  triggerKinds: { kind: string; label: string }[];
  limits: RunbookLimits;
  onSaved: (saved: Runbook) => void;
  onCancel: () => void;
}

/** Puts a runbook together: its name, its steps in order and the errors it is proposed for. */
export default function RunbookEditor({ runbook, from, runbooks, stepTypes, triggerKinds, limits, onSaved, onCancel }: RunbookEditorProps) {
  const start = runbook || from;
  const linkedTo = (kind: string) => runbooks.find((rb) => rb.id !== runbook?.id && rb.triggers?.includes(kind));
  const [name, setName] = useState(start?.name || '');
  const [description, setDescription] = useState(start?.description || '');
  const [steps, setSteps] = useState<StepDraft[]>(() => (start ? (start.steps || []).map(toDraft) : [toDraft({ type: 'restart' })]));
  // An error that already has a runbook keeps it: the server refuses a second one.
  const [triggers, setTriggers] = useState<string[]>(() => (start?.triggers || []).filter((kind) => runbook || !linkedTo(kind)));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => first.current?.focus(), []);

  const setStep = (index: number, step: Partial<StepDraft>) => setSteps((all) => all.map((s, i) => (i === index ? { ...s, ...step } : s)));
  const move = (index: number, by: 1 | -1) => setSteps((all) => {
    const next = [...all];
    [next[index], next[index + by]] = [next[index + by], next[index]];
    return next;
  });
  const toggle = (kind: string) => setTriggers((all) => (all.includes(kind) ? all.filter((t) => t !== kind) : [...all, kind]));

  const save = async (e: FormEvent) => {
    e.preventDefault();
    const built = buildSteps(steps, limits);
    const problem = name.trim() ? built.error || '' : 'Give the runbook a name.';
    setError(problem);
    if (problem) return;
    setSaving(true);
    try {
      onSaved(await request<Runbook>(runbook ? `/api/v1/runbooks/${runbook.id}` : '/api/v1/runbooks', 'Could not save the runbook.', runbook ? 'PUT' : 'POST', {
        name: name.trim(),
        description: description.trim() || null,
        steps: built.steps,
        triggers,
        // The version this edit starts from: the server refuses the save if someone saved a newer one meanwhile.
        ...(runbook?.version && { version: runbook.version }),
      }));
    } catch (err) {
      setError(messageOf(err));
      setSaving(false);
    }
  };

  const setting = (step: StepDraft, index: number) => {
    const input = (key: 'replicas' | 'seconds' | 'memory_limit', label: string, what: string, range?: [number, number]) => (
      <label className="zq-runbook-param">
        <span>{label}</span>
        <input
          className="form-input" value={step[key]} aria-label={`Step ${index + 1}: ${what}`} onChange={(e) => setStep(index, { [key]: e.target.value })}
          {...(range ? { type: 'number', min: range[0], max: range[1] } : { placeholder: 'optional, e.g. 512Mi' })}
        />
      </label>
    );
    if (step.type === 'scale_replicas') return input('replicas', 'Copies', 'copies', limits.replicas);
    if (step.type === 'wait') return input('seconds', 'Seconds', 'seconds', limits.wait_seconds);
    return step.type === 'scale_memory' ? input('memory_limit', 'At least', 'memory limit') : null;
  };

  return (
    <form className="zq-inline-form" onSubmit={save} noValidate aria-label={runbook ? 'Edit runbook' : 'New runbook'}>
      <div className="zq-tiles zq-tiles--fields">
        <label className="zq-field">
          <span>Name</span>
          <input ref={first} className="form-input" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="zq-field">
          <span>Description</span>
          <input className="form-input" maxLength={500} placeholder="What it is for, when to use it" value={description} onChange={(e) => setDescription(e.target.value)} />
        </label>
      </div>

      <fieldset className="zq-fieldset">
        <legend>Steps, run in order</legend>
        <ol className="zq-runbook-steps" aria-label="Runbook steps">
          {steps.map((step, index) => (
            <li key={index} className="zq-runbook-step">
              <span className="zq-runbook-step-num" aria-hidden="true">{index + 1}</span>
              <select
                className="form-input zq-runbook-step-type" value={step.type} aria-label={`Step ${index + 1}: type`}
                onChange={(e) => setStep(index, newStep(e.target.value, limits))}
              >
                {stepTypes.map((type) => <option key={type} value={type}>{STEPS[type] || type}</option>)}
              </select>
              {setting(step, index)}
              <div className="zq-runbook-step-actions">
                <button type="button" className="btn btn-secondary zq-btn-sm" onClick={() => move(index, -1)} disabled={index === 0} aria-label={`Move step ${index + 1} up`}>
                  <ArrowUp size={13} aria-hidden="true" />
                </button>
                <button type="button" className="btn btn-secondary zq-btn-sm" onClick={() => move(index, 1)} disabled={index === steps.length - 1} aria-label={`Move step ${index + 1} down`}>
                  <ArrowDown size={13} aria-hidden="true" />
                </button>
                <button type="button" className="btn btn-secondary zq-btn-sm zq-btn-danger" onClick={() => setSteps((all) => all.filter((_, i) => i !== index))} aria-label={`Remove step ${index + 1}`}>
                  <X size={13} aria-hidden="true" />
                </button>
              </div>
            </li>
          ))}
        </ol>
        <div className="zq-row-wrap">
          <button type="button" className="btn btn-secondary zq-btn-sm" onClick={() => setSteps((all) => [...all, newStep('check_healthy', limits)])} disabled={steps.length >= limits.max_steps}>
            <Plus size={13} aria-hidden="true" /> Add a step
          </button>
          <span className="zq-section-note">
            At most {limits.max_steps} steps and {limits.max_total_wait_seconds / 60} minutes of waiting. The run stops at the first step that fails.
          </span>
        </div>
      </fieldset>

      <fieldset className="zq-fieldset">
        <legend>Propose it for these errors</legend>
        <p className="zq-section-note">
          When one of these is diagnosed, this runbook is proposed instead of the built-in fix, and always waits for approval. Each error can be linked to one runbook.
        </p>
        <div className="zq-check-list">
          {triggerKinds.map(({ kind, label }) => {
            const other = linkedTo(kind);
            return (
              <label key={kind} className="zq-check">
                <input type="checkbox" checked={triggers.includes(kind)} onChange={() => toggle(kind)} />
                <span>{label} {other && <span className="zq-inc-muted">(now: {other.name})</span>}</span>
              </label>
            );
          })}
        </div>
      </fieldset>

      {error && <p className="zq-form-error" role="alert">{error}</p>}
      <div className="zq-row-wrap">
        <button type="submit" className="btn btn-primary" disabled={saving}>{saving ? 'Saving…' : runbook ? 'Save as a new version' : 'Create runbook'}</button>
        <button type="button" className="btn btn-secondary" onClick={onCancel} disabled={saving}>Cancel</button>
      </div>
    </form>
  );
}
