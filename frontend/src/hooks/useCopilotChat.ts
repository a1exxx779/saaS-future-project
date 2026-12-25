import { useCallback, useEffect, useRef, useState } from 'react';
import { apiFetch } from '../api/client';
import type { FleetCluster } from './useClusters';
import { formatAiProviderLabel } from '../utils/aiProviders';
import { soundFx } from '../utils/audioFx';

export interface CopilotMessage {
  id: number;
  role: 'user' | 'assistant';
  content: string;
  /** Who answered: the model, or "Built-in answers". */
  provider?: string;
  at: string;
}

/** What a person did with a fix the copilot proposed. It outlives the card, so reopening a chat can't send it twice. */
export interface FixDecision {
  state: 'sending' | 'sent' | 'refused' | 'dismissed';
  message?: string;
}

export interface CopilotChat {
  messages: CopilotMessage[];
  loading: boolean;
  send: (text: string) => Promise<void>;
  clear: () => void;
  decisions: Record<string, FixDecision>;
  decide: (id: string, decision: FixDecision) => void;
}

export interface CopilotChatOptions {
  greeting: string;
  clusters?: FleetCluster[];
  /** The incident the questions are about: the server tells the copilot what is recorded about it. */
  incidentId?: string;
}

const MAX_SENT = 20;
const MAX_CHARS = 8000;

/** A conversation with the copilot. */
export function useCopilotChat({ greeting, clusters = [], incidentId }: CopilotChatOptions): CopilotChat {
  const nextId = useRef(1);
  const message = (role: CopilotMessage['role'], content: string, provider?: string): CopilotMessage => ({
    id: nextId.current++, role, content, provider, at: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
  });
  const [messages, setMessages] = useState<CopilotMessage[]>(() => [message('assistant', greeting)]);
  const [loading, setLoading] = useState(false);
  const [decisions, setDecisions] = useState<Record<string, FixDecision>>({});

  const send = async (text: string) => {
    const question = text.trim();
    if (!question || loading) return;
    soundFx.playClick();
    const asked = [...messages, message('user', question)];
    setMessages(asked);
    setLoading(true);
    let answer: CopilotMessage;
    try {
      const res = await apiFetch('/api/v1/copilot/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          messages: asked.filter((m) => m.content.trim()).slice(-MAX_SENT).map((m) => ({ role: m.role, content: m.content.slice(0, MAX_CHARS) })),
          // The server reads the fleet itself; it uses this only for an organization without clusters.
          fleet_context: {
            total_clusters: clusters.length,
            total_pods: clusters.reduce((sum, c) => sum + (c.total_pods || 0), 0),
            clusters_summary: clusters.map((c) => `${c.name} (${c.overall_status})`).join(', '),
          },
          ...(incidentId ? { incident_id: incidentId } : {}),
        }),
      });
      if (!res.ok) throw new Error(`the server answered ${res.status}`);
      const data = await res.json();
      soundFx.playAiActivate();
      answer = message('assistant', String(data.content || '').trim() || 'The AI provider returned an empty answer. Try again.', data.provider);
    } catch (err) {
      answer = message('assistant', `The copilot couldn’t be reached (${err instanceof Error ? err.message : err}). Try again.`);
    }
    setMessages((prev) => [...prev, answer]);
    setLoading(false);
  };

  const clear = () => setMessages([message('assistant', 'The conversation was cleared.')]);
  const decide = useCallback((id: string, decision: FixDecision) => setDecisions((prev) => ({ ...prev, [id]: decision })), []);
  return { messages, loading, send, clear, decisions, decide };
}

/** Which AI answers, asked each time `active` turns true; empty until (or when) that isn't known. */
export function useCopilotProvider(active: boolean): string {
  const [label, setLabel] = useState('');
  useEffect(() => {
    if (!active) return undefined;
    let current = true;
    apiFetch('/api/v1/settings/ai-config')
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(String(res.status)))))
      .then((data) => {
        const ready = data?.enabled && (data.api_key_configured || data.provider === 'ollama' || data.ready);
        if (current) setLabel(ready ? formatAiProviderLabel(data.provider, data.model_name) : 'Built-in answers');
      })
      .catch(() => { if (current) setLabel(''); });
    return () => { current = false; };
  }, [active]);
  return label;
}
