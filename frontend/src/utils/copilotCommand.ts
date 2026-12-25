export interface ProposedCommand {
  namespace: string;
  /** The workload or pod the command names; null when it names none. */
  target: string | null;
  /** The fix ZELQORA would run for it; null for a command it can't run (describe, logs, apply...). */
  action: string | null;
}

/** What a kubectl command in the copilot's answer would change. */
export function parseProposedCommand(code: string): ProposedCommand {
  const target = /deployment\/([a-zA-Z0-9_-]+)/.exec(code) || /pod\/([a-zA-Z0-9_-]+)/.exec(code) || /pod\s+([a-zA-Z0-9_-]+)/.exec(code);
  let action: string | null = null;
  if (!code.includes('kubectl')) action = null;
  else if (code.includes('set resources') || code.includes('limits=memory')) action = 'scale_memory';
  else if (code.includes('rollout undo')) action = 'rollback';
  else if (code.includes('finalizers')) action = 'clear_finalizers';
  else if (code.includes('delete pod')) action = 'delete';
  else if (code.includes('rollout restart')) action = code.includes('deployment/coredns -n kube-system') ? 'coredns_reload' : 'restart';
  return { namespace: /-n\s+([a-zA-Z0-9_-]+)/.exec(code)?.[1] ?? 'default', target: target?.[1] ?? null, action };
}

export type AnswerPart = { kind: 'text' | 'code'; text: string };

/** An answer's text and its ``` blocks, in order. */
export function splitAnswer(content: string): AnswerPart[] {
  return content
    .split(/(```[\s\S]*?```)/g)
    .map((part): AnswerPart => (part.startsWith('```')
      ? { kind: 'code', text: part.replace(/^```[a-z]*\n?/i, '').replace(/\n?```$/, '').trim() }
      : { kind: 'text', text: part.replace(/^\n+|\n+$/g, '') }))
    .filter((part) => part.text);
}
