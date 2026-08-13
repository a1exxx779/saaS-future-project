import React, { useState } from 'react';
import { Bot, ArrowRight, Sparkles } from 'lucide-react';

export default function AiPromptBar({ onQuerySubmit }) {
  const [query, setQuery] = useState('');

  const examplePrompts = [
    "Show me all crashing pods in production",
    "How to fix Exit Code 137 OOMKilled?",
    "Which cluster has cost leaks?",
    "Generate 99.98% SLA report"
  ];

  const handleSubmit = (e) => {
    e.preventDefault();
    if (query.trim() && onQuerySubmit) {
      onQuerySubmit(query);
      setQuery('');
    }
  };

  const handleSelectExample = (promptText) => {
    setQuery(promptText);
    if (onQuerySubmit) {
      onQuerySubmit(promptText);
    }
  };

  return (
    <div style={{ position: 'fixed', bottom: '24px', left: 'calc(240px + (100% - 240px) / 2)', transform: 'translateX(-50%)', zIndex: 500, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '8px' }}>
      {/* Clickable Example Suggestions */}
      <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', justifyContent: 'center' }}>
        {examplePrompts.map((p, idx) => (
          <button 
            key={idx}
            type="button"
            onClick={() => handleSelectExample(p)}
            style={{
              background: 'rgba(15, 23, 42, 0.9)',
              border: '1px solid rgba(139, 92, 246, 0.3)',
              color: 'var(--text-secondary)',
              fontSize: '0.75rem',
              padding: '4px 10px',
              borderRadius: '12px',
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              gap: '4px',
              backdropFilter: 'blur(10px)'
            }}
          >
            <Sparkles size={12} color="var(--accent-cyan)" />
            {p}
          </button>
        ))}
      </div>

      {/* Floating Prompt Bar */}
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
          placeholder="Ask ZELQORA AI..."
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
