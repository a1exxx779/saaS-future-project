import React, { useState } from 'react';
import { Bot, ArrowRight } from 'lucide-react';

export default function AiPromptBar({ onQuerySubmit }) {
  const [query, setQuery] = useState('');

  const handleSubmit = (e) => {
    e.preventDefault();
    if (query.trim() && onQuerySubmit) {
      onQuerySubmit(query);
      setQuery('');
    }
  };

  return (
    <div style={{ position: 'fixed', bottom: '24px', left: 'calc(240px + (100% - 240px) / 2)', transform: 'translateX(-50%)', zIndex: 500, display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
      {/* Clean Floating Prompt Bar */}
      <form className="ai-floating-bar" onSubmit={handleSubmit} style={{ position: 'static', transform: 'none' }}>
        <div style={{
          width: '32px',
          height: '32px',
          borderRadius: '8px',
          background: 'linear-gradient(135deg, #8B5CF6, #06B6D4)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          boxShadow: '0 0 10px rgba(139, 92, 246, 0.5)'
        }}>
          <Bot size={18} color="#FFFFFF" />
        </div>

        <input 
          type="text"
          className="ai-input"
          placeholder="Ask AI Copilot..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />

        <button 
          type="submit"
          className="btn btn-primary"
          style={{ padding: '8px 14px', borderRadius: '10px', background: 'linear-gradient(135deg, #8B5CF6, #3B82F6)' }}
        >
          <ArrowRight size={16} />
        </button>
      </form>
    </div>
  );
}

