import { useEffect, useRef } from 'react';
import { Bot, Maximize2, Minimize2, Trash2, X } from 'lucide-react';
import type { FleetCluster } from '../hooks/useClusters';
import { useCopilotChat, useCopilotProvider } from '../hooks/useCopilotChat';
import type { TriggerToast } from '../hooks/useToast';
import type { UserResponse } from '../types/api';
import { soundFx } from '../utils/audioFx';
import { COPILOT_BUTTON_ID } from '../utils/copilotView';
import type { CopilotView } from '../utils/copilotView';
import CopilotConversation from './CopilotConversation';

export interface AiChatWindowProps {
  clusters?: FleetCluster[];
  user?: UserResponse | null;
  triggerToast?: TriggerToast;
  view: CopilotView;
  onViewChange: (view: CopilotView) => void;
}

const SUGGESTIONS = ['Are any pods failing?', 'How to fix Exit Code 137?', 'What is idle and costs money?', 'kubectl cheat sheet'];

/** The copilot's window, for questions about every cluster. The button that opens it is in the header, where it covers
 * nothing. One about a single incident is on the incident's page (IncidentCopilot). */
export default function AiChatWindow({ clusters = [], user, triggerToast, view, onViewChange }: AiChatWindowProps) {
  const isOpen = view !== 'closed';
  const isMinimized = view === 'minimized';
  const windowRef = useRef<HTMLDivElement>(null);
  const provider = useCopilotProvider(isOpen);
  const chat = useCopilotChat({
    greeting: 'I can see what your clusters last reported. Ask me why a pod fails, how to fix it, or what is idle.', clusters,
  });

  // The button is far from the window in the page, so the keyboard follows: in when it opens, back when it closes.
  useEffect(() => {
    if (isOpen) windowRef.current?.focus();
  }, [isOpen]);

  const close = () => {
    soundFx.playClick();
    onViewChange('closed');
    document.getElementById(COPILOT_BUTTON_ID)?.focus();
  };

  if (!isOpen) return null;
  const resize = isMinimized ? 'Maximize' : 'Minimize';
  return (
    <div ref={windowRef} role="region" aria-label="Copilot" tabIndex={-1} className={`copilot-window ${isMinimized ? 'is-minimized' : ''}`}>
      <div className="copilot-head">
        <Bot size={18} aria-hidden="true" />
        <div className="copilot-title">
          <strong>Copilot</strong>
          <span>{provider}</span>
        </div>
        {!isMinimized && (
          <button type="button" className="copilot-icon-btn" onClick={chat.clear} title="Clear history" aria-label="Clear history">
            <Trash2 size={15} aria-hidden="true" />
          </button>
        )}
        <button type="button" className="copilot-icon-btn" onClick={() => onViewChange(isMinimized ? 'open' : 'minimized')} title={resize} aria-label={resize}>
          {isMinimized ? <Maximize2 size={15} aria-hidden="true" /> : <Minimize2 size={15} aria-hidden="true" />}
        </button>
        <button type="button" className="copilot-icon-btn" onClick={close} title="Close chat" aria-label="Close chat">
          <X size={16} aria-hidden="true" />
        </button>
      </div>
      {!isMinimized && (
        <CopilotConversation
          chat={chat}
          suggestions={SUGGESTIONS}
          placeholder="Ask about your clusters"
          clusters={clusters}
          canSend={user?.role !== 'viewer'}
          triggerToast={triggerToast}
        />
      )}
    </div>
  );
}
