import { Fragment, useEffect, useRef, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { Send } from 'lucide-react';
import type { CopilotChat } from '../hooks/useCopilotChat';
import type { FleetCluster } from '../hooks/useClusters';
import type { TriggerToast } from '../hooks/useToast';
import { splitAnswer } from '../utils/copilotCommand';
import CopilotFixCard, { type KnownWorkload } from './CopilotFixCard';

export interface CopilotConversationProps {
  chat: CopilotChat;
  /** Questions to start with, shown until one is asked. */
  suggestions: string[];
  placeholder: string;
  clusters: FleetCluster[];
  known?: KnownWorkload;
  canSend: boolean;
  onFixSent?: () => void;
  triggerToast?: TriggerToast;
}

/** **bold** and `code`, as elements: the answer's text is never used as HTML. */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*.*?\*\*|`[^`]+`)/g).map((token, i) => {
    if (token.length > 4 && token.startsWith('**') && token.endsWith('**')) return <strong key={i}>{inline(token.slice(2, -2))}</strong>;
    if (token.length > 2 && token.startsWith('`') && token.endsWith('`')) return <code key={i}>{token.slice(1, -1)}</code>;
    return <Fragment key={i}>{token}</Fragment>;
  });
}

/** The messages of a copilot chat and the box to ask the next question. */
export default function CopilotConversation({
  chat, suggestions, placeholder, clusters, known, canSend, onFixSent, triggerToast,
}: CopilotConversationProps) {
  const { messages, loading, send, decisions, decide } = chat;
  const [input, setInput] = useState('');
  const list = useRef<HTMLDivElement>(null);

  // The last question goes to the top, with its answer below: a long answer is read from its start. Only the list
  // scrolls, never the page around it.
  useEffect(() => {
    const box = list.current;
    const question = [...(box?.querySelectorAll<HTMLElement>('.is-user') ?? [])].pop();
    if (box && question) box.scrollTop += question.getBoundingClientRect().top - box.getBoundingClientRect().top - 8;
  }, [messages, loading]);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!input.trim() || loading) return;
    send(input);
    setInput('');
  };

  return (
    <div className="zq-chat">
      {/* Reachable with the keyboard, because it scrolls. */}
      <div ref={list} className="zq-chat-messages" role="log" aria-label="Conversation" tabIndex={0}>
        {messages.map((m) => (
          <div key={m.id} className={`zq-chat-message is-${m.role}`}>
            <span className="zq-visually-hidden">{m.role === 'user' ? 'You:' : 'Copilot:'}</span>
            <div className="zq-chat-bubble">
              {splitAnswer(m.content).map((part, i) => {
                const id = `${m.id}-${i}`;
                return part.kind === 'text' ? <p key={id}>{inline(part.text)}</p> : (
                  <CopilotFixCard
                    key={id}
                    code={part.text}
                    decision={decisions[id]}
                    onDecide={(decision) => decide(id, decision)}
                    clusters={clusters}
                    known={known}
                    canSend={canSend}
                    onSent={onFixSent}
                    triggerToast={triggerToast}
                  />
                );
              })}
            </div>
            <span className="zq-chat-meta">{[m.at, m.provider].filter(Boolean).join(', ')}</span>
          </div>
        ))}
        {loading && <p className="zq-chat-thinking">Thinking…</p>}
      </div>

      {messages.length <= 1 && (
        <div className="zq-chat-suggestions">
          {suggestions.map((question) => (
            <button key={question} type="button" className="btn btn-secondary zq-inc-btn-sm" onClick={() => send(question)} disabled={loading}>
              {question}
            </button>
          ))}
        </div>
      )}

      <form className="zq-chat-form" onSubmit={submit}>
        <input
          type="text"
          className="form-input"
          maxLength={8000}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={placeholder}
          aria-label={placeholder}
        />
        <button type="submit" className="btn btn-primary" disabled={!input.trim() || loading} aria-label="Send">
          <Send size={16} aria-hidden="true" />
        </button>
      </form>
    </div>
  );
}
