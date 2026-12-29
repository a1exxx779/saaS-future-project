export interface RunbookStep {
  type: string;
  replicas?: number | null;
  seconds?: number | null;
  memory_limit?: string | null;
}

export interface Runbook {
  id: string;
  name: string;
  description?: string | null;
  version: number;
  steps?: RunbookStep[];
  /** The steps in words. */
  step_texts?: string[];
  /** The kinds of errors it is proposed for. */
  triggers?: string[];
}

/** One to start from. It is nobody's runbook until somebody saves it. */
export interface ReadyMadeRunbook {
  name: string;
  description: string;
  steps: RunbookStep[];
  step_texts: string[];
  triggers: string[];
}

export interface RunbookLimits {
  max_steps: number;
  replicas: [number, number];
  wait_seconds: [number, number];
  max_total_wait_seconds: number;
}

/** GET /api/v1/runbooks */
export interface RunbookList {
  runbooks?: Runbook[];
  step_types?: { type: string }[];
  trigger_kinds?: { kind: string; label: string }[];
  limits?: Partial<RunbookLimits>;
  min_agent_version?: string;
  ready_made?: ReadyMadeRunbook[];
}

/** A step as the editor holds it: every parameter as text, so a half-typed number stays editable. */
export interface StepDraft {
  type: string;
  replicas: string;
  seconds: string;
  memory_limit: string;
}

export const DEFAULT_LIMITS: RunbookLimits = { max_steps: 10, replicas: [1, 50], wait_seconds: [5, 600], max_total_wait_seconds: 1800 };

const CHANGES = new Set(['restart', 'rollback', 'scale_memory', 'scale_replicas', 'delete_pod']);
const MEMORY_LIMIT = /^[1-9][0-9]{1,5}Mi$/;

export const toDraft = (step: RunbookStep): StepDraft => ({
  type: step.type, replicas: step.replicas == null ? '' : String(step.replicas), seconds: step.seconds == null ? '' : String(step.seconds), memory_limit: step.memory_limit || '',
});

/** A step of a type just chosen, with a usable first value. */
export const newStep = (type: string, limits: RunbookLimits): StepDraft =>
  toDraft({ type, replicas: type === 'scale_replicas' ? 2 : null, seconds: type === 'wait' ? Math.max(30, limits.wait_seconds[0]) : null });

const wholeNumber = (text: string) => (/^\d+$/.test(text.trim()) ? Number(text.trim()) : NaN);

/**
 * The steps the server gets, or the first problem in words. The server checks them again (and the agent once more):
 * this only says what is wrong before saving.
 */
export function buildSteps(drafts: StepDraft[], limits: RunbookLimits = DEFAULT_LIMITS): { steps?: RunbookStep[]; error?: string } {
  if (drafts.length === 0) return { error: 'Add at least one step.' };
  if (drafts.length > limits.max_steps) return { error: `A runbook has at most ${limits.max_steps} steps.` };
  const steps: RunbookStep[] = [];
  let totalWait = 0;
  for (const [i, d] of drafts.entries()) {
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
  if (totalWait > limits.max_total_wait_seconds) return { error: `The waits add up to ${totalWait} s; at most ${limits.max_total_wait_seconds} s.` };
  if (!steps.some((s) => CHANGES.has(s.type))) {
    return { error: 'A runbook needs at least one step that changes something: waits and checks alone do nothing.' };
  }
  return { steps };
}
