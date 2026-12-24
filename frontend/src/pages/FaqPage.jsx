import React, { useState, useMemo, useRef, useEffect, useId } from 'react';
import { 
  Search, 
  HelpCircle, 
  ShieldCheck, 
  Zap, 
  Globe, 
  DollarSign, 
  Bot, 
  Rocket, 
  Users,
  ChevronDown, 
  ChevronUp, 
  Copy, 
  Check, 
  ExternalLink,
  Layers,
  ArrowRight
} from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { activatableProps } from '../utils/a11y';
import { FAQ_CATEGORIES, FAQ_DATA } from './faqContent';

const CATEGORY_ICONS = {
  'getting-started': Rocket,
  security: ShieldCheck,
  accounts: Users,
  'self-healing': Zap,
  connectivity: Globe,
  finops: DollarSign,
  'ai-copilot': Bot,
};

const CATEGORIES = [
  { id: 'all', label: 'All FAQs', icon: Layers, count: FAQ_DATA.length },
  ...Object.entries(FAQ_CATEGORIES).map(([id, { label }]) => ({
    id,
    label,
    icon: CATEGORY_ICONS[id],
    count: FAQ_DATA.filter((faq) => faq.category === id).length,
  })),
];

// The badge of each question, in its category's colour.
const FAQS = FAQ_DATA.map((faq) => {
  const { label, color } = FAQ_CATEGORIES[faq.category];
  return {
    ...faq,
    categoryLabel: label,
    badgeColor: `rgba(var(--rgb-${color}-500), 0.2)`,
    badgeBorder: `rgba(var(--rgb-${color}-500), 0.4)`,
    badgeText: `var(--color-${color}-400)`,
  };
});

/** Everything a question says, for the search: its text without the ** and ` marks. */
const searchText = (faq) =>
  [faq.question, faq.answer, faq.tip, ...(faq.bulletPoints || []), ...(faq.steps || []).map((step) => step.title), ...faq.tags]
    .filter(Boolean).join('\n').replace(/\*\*|`/g, '').toLowerCase();

/** Text with **bold** and `code` (also inside bold) shown as such. */
function FormattedText({ text }) {
  return text.split(/(\*\*.+?\*\*|`[^`]+`)/g).map((part, i) => {
    if (part.startsWith('**')) return <strong key={i} className="zq-faq-strong"><FormattedText text={part.slice(2, -2)} /></strong>;
    if (part.startsWith('`')) return <code key={i} className="zq-faq-code">{part.slice(1, -1)}</code>;
    return part;
  });
}

export default function FaqPage({ onOpenCopilot, onOpenDocs }) {
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedCategory, setSelectedCategory] = useState('all');
  const [expandedId, setExpandedId] = useState('self-healing-tailored-scenarios');
  const [copiedCodeId, setCopiedCodeId] = useState(null);
  const [isComboboxOpen, setIsComboboxOpen] = useState(false);
  const [focusedIndex, setFocusedIndex] = useState(-1);
  const suggestionsId = useId();

  const comboboxRef = useRef(null);

  const toggleAccordion = (id) => {
    soundFx.playClick();
    setExpandedId(prev => (prev === id ? null : id));
  };

  const copyCode = (code, id) => {
    soundFx.playClick();
    navigator.clipboard.writeText(code);
    setCopiedCodeId(id);
    setTimeout(() => setCopiedCodeId(null), 2000);
  };

  // Filter questions for display
  const filteredFaqs = useMemo(() => {
    return FAQS.filter(faq => {
      const matchesCategory = selectedCategory === 'all' || faq.category === selectedCategory;
      const q = searchQuery.toLowerCase().trim();
      if (!q) return matchesCategory;

      return matchesCategory && searchText(faq).includes(q);
    });
  }, [selectedCategory, searchQuery]);

  // Suggestions for interactive combobox dropdown (Top 6 matches)
  const suggestions = useMemo(() => {
    const q = searchQuery.toLowerCase().trim();
    if (!q) return [];
    return FAQS.filter(faq => 
      faq.question.toLowerCase().includes(q) ||
      faq.tags.some(tag => tag.toLowerCase().includes(q))
    ).slice(0, 6);
  }, [searchQuery]);

  // Handle selecting a question directly from the combobox
  const handleSelectSuggestion = (faq) => {
    soundFx.playClick();
    setSelectedCategory('all');
    setExpandedId(faq.id);
    setIsComboboxOpen(false);
    setSearchQuery('');
    setTimeout(() => {
      const elem = document.getElementById(`faq-card-${faq.id}`);
      if (elem) {
        elem.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    }, 100);
  };

  // Keyboard navigation for combobox
  const handleKeyDown = (e) => {
    if (!isComboboxOpen || suggestions.length === 0) return;

    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setFocusedIndex(prev => (prev < suggestions.length - 1 ? prev + 1 : 0));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setFocusedIndex(prev => (prev > 0 ? prev - 1 : suggestions.length - 1));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (focusedIndex >= 0 && focusedIndex < suggestions.length) {
        handleSelectSuggestion(suggestions[focusedIndex]);
      }
    } else if (e.key === 'Escape') {
      setIsComboboxOpen(false);
    }
  };

  // Close combobox on outside click
  useEffect(() => {
    const handleClickOutside = (e) => {
      if (comboboxRef.current && !comboboxRef.current.contains(e.target)) {
        setIsComboboxOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '24px' }}>
      {/* Hero Header */}
      <div style={{
        background: 'linear-gradient(135deg, rgba(var(--rgb-slate-800), 0.8), rgba(var(--rgb-slate-900), 0.95))',
        border: '1px solid var(--border-color)',
        borderRadius: '16px',
        padding: '28px 32px',
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
        flexWrap: 'wrap',
        gap: '20px',
        position: 'relative',
        overflow: 'hidden'
      }}>
        {/* Glow Accent */}
        <div style={{
          position: 'absolute',
          top: '-40px',
          right: '-40px',
          width: '200px',
          height: '200px',
          background: 'radial-gradient(circle, rgba(var(--rgb-violet-500), 0.25) 0%, transparent 70%)',
          borderRadius: '50%',
          pointerEvents: 'none'
        }} />

        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '8px' }}>
            <div style={{
              width: '36px',
              height: '36px',
              flexShrink: 0,
              borderRadius: '10px',
              background: 'linear-gradient(135deg, var(--color-blue-500), var(--color-violet-500))',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              boxShadow: '0 0 15px rgba(var(--rgb-violet-500), 0.4)'
            }}>
              <HelpCircle size={20} color="var(--color-white)" />
            </div>
            <h2 style={{ fontSize: '1.4rem', fontWeight: 800, color: 'var(--color-white)', margin: 0 }}>
              ZELQORA Knowledge Base & FAQ
            </h2>
          </div>
          <p style={{ fontSize: '0.85rem', color: 'var(--text-muted)', margin: 0, maxWidth: '680px', lineHeight: '1.45' }}>
            How ZELQORA connects to your clusters, what it can see and change, and how accounts, fixes, costs and AI work.
          </p>
        </div>

        {/* Quick Action Buttons */}
        <div style={{ display: 'flex', gap: '10px' }}>
          {onOpenDocs && (
            <button 
              className="btn btn-secondary"
              onClick={() => { soundFx.playClick(); onOpenDocs(); }}
              style={{ display: 'flex', alignItems: 'center', gap: '8px', padding: '8px 14px', fontSize: '0.82rem' }}
            >
              <ExternalLink size={14} />
              <span>Setup Manual</span>
            </button>
          )}
          {onOpenCopilot && (
            <button 
              className="btn btn-primary"
              onClick={() => { soundFx.playClick(); onOpenCopilot(); }}
              style={{ display: 'flex', alignItems: 'center', gap: '8px', padding: '8px 14px', fontSize: '0.82rem' }}
            >
              <Bot size={14} />
              <span>Ask AI Copilot</span>
            </button>
          )}
        </div>
      </div>

      {/* Interactive Searchable Combobox & Category Filter Strip */}
      <div 
        ref={comboboxRef}
        style={{
          background: 'var(--bg-card)',
          border: '1px solid var(--border-color)',
          borderRadius: '16px',
          padding: '20px 24px',
          display: 'flex',
          flexDirection: 'column',
          gap: '16px',
          position: 'relative'
        }}
      >
        {/* Search Input with Combobox Dropdown */}
        <div style={{ position: 'relative', width: '100%' }}>
          <Search size={18} color="var(--text-muted)" style={{ position: 'absolute', left: '14px', top: '50%', transform: 'translateY(-50%)' }} />
          <input 
            type="text"
            placeholder="Search the FAQ, for example OOM, SAML or Secrets"
            value={searchQuery}
            onFocus={() => setIsComboboxOpen(true)}
            onChange={(e) => {
              setSearchQuery(e.target.value);
              setIsComboboxOpen(true);
              setFocusedIndex(-1);
            }}
            onKeyDown={handleKeyDown}
            role="combobox"
            aria-label="Search the FAQ"
            aria-autocomplete="list"
            aria-expanded={isComboboxOpen && suggestions.length > 0}
            aria-controls={suggestionsId}
            aria-activedescendant={isComboboxOpen && focusedIndex >= 0 && focusedIndex < suggestions.length ? `${suggestionsId}-${focusedIndex}` : undefined}
            style={{
              width: '100%',
              padding: '12px 14px 12px 42px',
              background: 'var(--color-ink-900)',
              border: isComboboxOpen && suggestions.length > 0 ? '1px solid var(--accent-cyan)' : '1px solid var(--border-color)',
              borderRadius: isComboboxOpen && suggestions.length > 0 ? '10px 10px 0 0' : '10px',
              color: 'var(--color-white)',
              fontSize: '0.9rem',
              outline: 'none',
              transition: 'border 0.2s ease'
            }}
          />
          {searchQuery && (
            <button 
              onClick={() => { setSearchQuery(''); setIsComboboxOpen(false); }}
              style={{
                position: 'absolute',
                right: '12px',
                top: '50%',
                transform: 'translateY(-50%)',
                background: 'transparent',
                border: 'none',
                color: 'var(--text-muted)',
                cursor: 'pointer',
                fontSize: '0.8rem'
              }}
            >
              Clear
            </button>
          )}

          {/* Floating Searchable Combobox Dropdown */}
          {isComboboxOpen && suggestions.length > 0 && (
            <div style={{
              position: 'absolute',
              top: '100%',
              left: 0,
              right: 0,
              background: 'rgba(var(--rgb-ink-800), 0.98)',
              backdropFilter: 'blur(16px)',
              border: '1px solid var(--accent-cyan)',
              borderTop: 'none',
              borderRadius: '0 0 12px 12px',
              boxShadow: '0 15px 35px rgba(var(--rgb-black), 0.7), 0 0 20px rgba(var(--rgb-sky-400), 0.2)',
              zIndex: 1000,
              maxHeight: '320px',
              overflowY: 'auto'
            }}>
              <div style={{ padding: '6px 12px', fontSize: '0.72rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em', borderBottom: '1px solid rgba(var(--rgb-white), 0.06)' }}>
                Matching Questions ({suggestions.length}) • Press Enter or Click to Jump
              </div>
              <div id={suggestionsId} role="listbox" aria-label="Matching questions">
              {suggestions.map((faq, idx) => (
                <div
                  key={faq.id}
                  id={`${suggestionsId}-${idx}`}
                  role="option"
                  aria-selected={focusedIndex === idx}
                  onClick={() => handleSelectSuggestion(faq)}
                  onMouseEnter={() => setFocusedIndex(idx)}
                  style={{
                    padding: '10px 14px',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    cursor: 'pointer',
                    background: focusedIndex === idx ? 'rgba(var(--rgb-sky-400), 0.12)' : 'transparent',
                    borderBottom: idx < suggestions.length - 1 ? '1px solid rgba(var(--rgb-white), 0.04)' : 'none',
                    transition: 'background 0.15s ease'
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '10px', overflow: 'hidden' }}>
                    <span style={{ fontSize: '0.85rem', color: focusedIndex === idx ? 'var(--color-sky-400)' : 'var(--color-slate-100)', fontWeight: 600, whiteSpace: 'nowrap', textOverflow: 'ellipsis', overflow: 'hidden' }}>
                      {faq.question}
                    </span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexShrink: 0 }}>
                    <span className="badge" style={{ background: faq.badgeColor, color: faq.badgeText, border: `1px solid ${faq.badgeBorder}`, fontSize: '0.68rem', padding: '2px 8px' }}>
                      {faq.categoryLabel}
                    </span>
                    <ArrowRight size={14} color={focusedIndex === idx ? 'var(--color-sky-400)' : 'var(--text-muted)'} />
                  </div>
                </div>
              ))}
              </div>
            </div>
          )}
        </div>

        {/* Category Filter Pills with Live Counts */}
        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
          {CATEGORIES.map(cat => {
            const Icon = cat.icon;
            const isSelected = selectedCategory === cat.id;
            return (
              <button
                key={cat.id}
                onClick={() => { soundFx.playClick(); setSelectedCategory(cat.id); }}
                style={{
                  background: isSelected ? 'linear-gradient(135deg, var(--color-blue-500), var(--color-violet-500))' : 'var(--color-ink-900)',
                  color: isSelected ? 'var(--color-white)' : 'var(--text-muted)',
                  border: isSelected ? '1px solid var(--color-violet-500)' : '1px solid var(--border-color)',
                  borderRadius: '8px',
                  padding: '7px 14px',
                  fontSize: '0.8rem',
                  fontWeight: 600,
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '8px',
                  transition: 'all 0.2s ease',
                  boxShadow: isSelected ? '0 0 15px rgba(var(--rgb-violet-500), 0.35)' : 'none'
                }}
              >
                <Icon size={14} color={isSelected ? 'var(--color-white)' : 'var(--text-muted)'} />
                <span>{cat.label}</span>
                <span style={{
                  fontSize: '0.72rem',
                  background: isSelected ? 'rgba(var(--rgb-white), 0.2)' : 'rgba(var(--rgb-white), 0.06)',
                  padding: '1px 6px',
                  borderRadius: '10px'
                }}>
                  {cat.count}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* FAQ Accordion List */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
        {filteredFaqs.length === 0 ? (
          <div style={{
            background: 'var(--bg-card)',
            border: '1px dashed var(--border-color)',
            borderRadius: '16px',
            padding: '48px 24px',
            textAlign: 'center'
          }}>
            <HelpCircle size={40} color="var(--text-muted)" style={{ margin: '0 auto 12px' }} />
            <h3 style={{ color: 'var(--color-white)', fontSize: '1.1rem', marginBottom: '6px' }}>No matching questions found</h3>
            <p style={{ color: 'var(--text-muted)', fontSize: '0.85rem', marginBottom: '16px' }}>
              Try searching with different words, or ask the AI Copilot.
            </p>
            <div style={{ display: 'flex', gap: '10px', justifyContent: 'center' }}>
              <button 
                className="btn btn-secondary"
                onClick={() => { setSearchQuery(''); setSelectedCategory('all'); }}
                style={{ fontSize: '0.82rem' }}
              >
                Reset Filters
              </button>
              {onOpenCopilot && (
                <button 
                  className="btn btn-primary"
                  onClick={onOpenCopilot}
                  style={{ fontSize: '0.82rem', display: 'flex', alignItems: 'center', gap: '6px' }}
                >
                  <Bot size={14} />
                  <span>Ask AI Copilot</span>
                </button>
              )}
            </div>
          </div>
        ) : (
          filteredFaqs.map((faq) => {
            const isExpanded = expandedId === faq.id;
            return (
              <div 
                id={`faq-card-${faq.id}`}
                key={faq.id}
                style={{
                  background: isExpanded ? 'rgba(var(--rgb-slate-900), 0.95)' : 'var(--bg-card)',
                  border: isExpanded ? `1px solid ${faq.badgeBorder}` : '1px solid var(--border-color)',
                  borderRadius: '14px',
                  overflow: 'hidden',
                  transition: 'all 0.25s cubic-bezier(0.4, 0, 0.2, 1)',
                  boxShadow: isExpanded ? `0 10px 30px rgba(var(--rgb-black), 0.5), 0 0 20px ${faq.badgeColor}` : 'none'
                }}
              >
                {/* Accordion Header */}
                <div 
                  {...activatableProps(() => toggleAccordion(faq.id))}
                  aria-expanded={isExpanded}
                  aria-controls={`faq-answer-${faq.id}`}
                  style={{
                    padding: '18px 24px',
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    cursor: 'pointer',
                    userSelect: 'none',
                    background: isExpanded ? 'rgba(var(--rgb-white), 0.02)' : 'transparent'
                  }}
                >
                  <div className="zq-faq-question">
                    <span 
                      className="badge" 
                      style={{ 
                        background: faq.badgeColor, 
                        color: faq.badgeText, 
                        border: `1px solid ${faq.badgeBorder}`,
                        fontSize: '0.72rem',
                        fontWeight: 700,
                        flexShrink: 0
                      }}
                    >
                      {faq.categoryLabel}
                    </span>
                    <h3 style={{ 
                      fontSize: '0.96rem', 
                      fontWeight: 700, 
                      color: isExpanded ? 'var(--color-white)' : 'var(--color-slate-200)', 
                      margin: 0,
                      lineHeight: '1.4'
                    }}>
                      {faq.question}
                    </h3>
                  </div>

                  <div style={{
                    width: '28px',
                    height: '28px',
                    borderRadius: '8px',
                    background: isExpanded ? 'rgba(var(--rgb-white), 0.1)' : 'rgba(var(--rgb-white), 0.04)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    color: isExpanded ? 'var(--color-white)' : 'var(--text-muted)',
                    flexShrink: 0
                  }}>
                    {isExpanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
                  </div>
                </div>

                {/* Accordion Body */}
                {isExpanded && (
                  <div id={`faq-answer-${faq.id}`} style={{
                    padding: '0 24px 24px 24px',
                    borderTop: '1px solid rgba(var(--rgb-white), 0.05)',
                    paddingTop: '18px',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '16px'
                  }}>
                    {/* Plain Text Answer */}
                    <div style={{ 
                      fontSize: '0.9rem', 
                      color: 'var(--color-slate-300)', 
                      lineHeight: '1.65',
                      letterSpacing: '0.01em'
                    }}>
                      {faq.answer.split('\n\n').map((paragraph, pIdx) => (
                        <p key={pIdx} style={{ margin: pIdx === 0 ? 0 : '10px 0 0 0' }}>
                          <FormattedText text={paragraph} />
                        </p>
                      ))}
                    </div>

                    {/* Bullet Points */}
                    {faq.bulletPoints && (
                      <div style={{
                        background: 'rgba(var(--rgb-black), 0.3)',
                        border: '1px solid rgba(var(--rgb-white), 0.05)',
                        borderRadius: '10px',
                        padding: '14px 18px',
                        display: 'flex',
                        flexDirection: 'column',
                        gap: '10px'
                      }}>
                        {faq.bulletPoints.map((pt, ptIdx) => (
                          <div key={ptIdx} style={{ display: 'flex', alignItems: 'flex-start', gap: '10px', fontSize: '0.86rem', color: 'var(--color-slate-200)', lineHeight: '1.5' }}>
                            <span style={{ color: faq.badgeText, fontSize: '1rem', lineHeight: '1.2' }}>•</span>
                            <span>
                              <FormattedText text={pt} />
                            </span>
                          </div>
                        ))}
                      </div>
                    )}

                    {/* Interactive Code Snippets / Steps */}
                    {faq.steps && (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
                        {faq.steps.map((step, sIdx) => (
                          <div 
                            key={sIdx}
                            style={{
                              background: 'var(--color-ink-950)',
                              border: '1px solid var(--border-color)',
                              borderRadius: '10px',
                              overflow: 'hidden'
                            }}
                          >
                            <div style={{
                              padding: '8px 14px',
                              background: 'var(--color-ink-600)',
                              borderBottom: '1px solid rgba(var(--rgb-white), 0.06)',
                              fontSize: '0.78rem',
                              fontWeight: 600,
                              color: 'var(--color-slate-400)',
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center'
                            }}>
                              <span>{step.title}</span>
                              <button
                                onClick={() => copyCode(step.code, `${faq.id}-step-${sIdx}`)}
                                style={{
                                  background: 'transparent',
                                  border: 'none',
                                  color: copiedCodeId === `${faq.id}-step-${sIdx}` ? 'var(--color-emerald-500)' : 'var(--color-slate-500)',
                                  cursor: 'pointer',
                                  fontSize: '0.74rem',
                                  display: 'flex',
                                  alignItems: 'center',
                                  gap: '4px'
                                }}
                              >
                                {copiedCodeId === `${faq.id}-step-${sIdx}` ? <Check size={12} /> : <Copy size={12} />}
                                <span>{copiedCodeId === `${faq.id}-step-${sIdx}` ? 'Copied' : 'Copy'}</span>
                              </button>
                            </div>
                            <pre style={{
                              margin: 0,
                              padding: '12px 14px',
                              color: 'var(--color-emerald-200)',
                              fontSize: '0.82rem',
                              fontFamily: 'monospace',
                              overflowX: 'auto',
                              lineHeight: '1.4'
                            }}>
                              <code>{step.code}</code>
                            </pre>
                          </div>
                        ))}
                      </div>
                    )}

                    {/* Pro Tip */}
                    {faq.tip && (
                      <div style={{
                        background: 'rgba(var(--rgb-blue-500), 0.08)',
                        border: '1px solid rgba(var(--rgb-blue-500), 0.25)',
                        borderRadius: '10px',
                        padding: '12px 16px',
                        fontSize: '0.84rem',
                        color: 'var(--color-blue-300)',
                        display: 'flex',
                        alignItems: 'center',
                        gap: '10px'
                      }}>
                        <span aria-hidden="true" style={{ fontSize: '1rem' }}>💡</span>
                        <span><FormattedText text={faq.tip} /></span>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
