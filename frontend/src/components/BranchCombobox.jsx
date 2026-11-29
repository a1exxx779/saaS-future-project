import React, { useState, useRef, useEffect } from 'react';
import { GitBranch, Search, Check, ChevronDown, Plus, X } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function BranchCombobox({
  activeBranch,
  availableBranches = [],
  onSelectBranch
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [search, setSearch] = useState('');
  const dropdownRef = useRef(null);
  const searchInputRef = useRef(null);

  // Close dropdown on outside click
  useEffect(() => {
    const handleClickOutside = (event) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target)) {
        setIsOpen(false);
      }
    };
    if (isOpen) {
      document.addEventListener('mousedown', handleClickOutside);
      setTimeout(() => searchInputRef.current?.focus(), 50);
    }
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
    };
  }, [isOpen]);

  const filteredBranches = availableBranches.filter(b => 
    b.toLowerCase().includes(search.toLowerCase().trim())
  );

  const isExactMatch = availableBranches.some(
    b => b.toLowerCase() === search.toLowerCase().trim()
  );

  const handleSelect = (branch) => {
    soundFx.playClick();
    onSelectBranch(branch);
    setIsOpen(false);
    setSearch('');
  };

  return (
    <div
      ref={dropdownRef}
      onKeyDown={(e) => {
        if (isOpen && e.key === 'Escape') {
          e.preventDefault();
          e.stopPropagation();
          setIsOpen(false);
        }
      }}
      style={{ position: 'relative', display: 'inline-block' }}
    >
      {/* Trigger Button */}
      <button
        type="button"
        onClick={() => {
          soundFx.playClick();
          setIsOpen(!isOpen);
        }}
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: '8px',
          background: 'rgba(11, 17, 32, 0.95)',
          border: `1px solid ${isOpen ? '#10B981' : 'rgba(139, 92, 246, 0.4)'}`,
          borderRadius: '8px',
          color: '#34D399',
          padding: '6px 12px',
          fontSize: '0.82rem',
          fontFamily: 'monospace',
          fontWeight: 700,
          cursor: 'pointer',
          boxShadow: isOpen ? '0 0 15px rgba(16, 185, 129, 0.3)' : 'none',
          transition: 'all 0.2s ease'
        }}
      >
        <GitBranch size={15} color="var(--accent-cyan)" />
        <span>{activeBranch || 'select-branch'}</span>
        <ChevronDown size={14} color="var(--text-muted)" style={{ transform: isOpen ? 'rotate(180deg)' : 'none', transition: 'transform 0.2s' }} />
      </button>

      {/* Dropdown Popover */}
      {isOpen && (
        <div style={{
          position: 'absolute',
          top: 'calc(100% + 6px)',
          left: 0,
          width: '280px',
          maxHeight: '340px',
          background: '#0B1120',
          border: '1px solid rgba(139, 92, 246, 0.4)',
          borderRadius: '12px',
          boxShadow: '0 10px 30px rgba(0, 0, 0, 0.7), 0 0 20px rgba(139, 92, 246, 0.15)',
          zIndex: 1000,
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden'
        }}>
          {/* Header with Search Box */}
          <div style={{ padding: '10px 12px', borderBottom: '1px solid rgba(255,255,255,0.08)', background: 'rgba(0,0,0,0.3)' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '6px' }}>
              <span style={{ fontSize: '0.72rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em', fontWeight: 700 }}>
                Switch Target Branch
              </span>
              <span style={{ fontSize: '0.68rem', color: 'var(--accent-cyan)', background: 'rgba(6, 182, 212, 0.15)', padding: '1px 6px', borderRadius: '4px' }}>
                {availableBranches.length} branches
              </span>
            </div>

            <div style={{ position: 'relative' }}>
              <Search size={13} color="var(--text-muted)" style={{ position: 'absolute', left: '8px', top: '50%', transform: 'translateY(-50%)' }} />
              <input
                ref={searchInputRef}
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search or jump to branch..."
                style={{
                  width: '100%',
                  padding: '6px 26px 6px 28px',
                  background: 'rgba(0, 0, 0, 0.5)',
                  border: '1px solid rgba(139, 92, 246, 0.3)',
                  borderRadius: '6px',
                  color: '#FFFFFF',
                  fontSize: '0.78rem',
                  outline: 'none',
                  fontFamily: 'monospace'
                }}
              />
              {search && (
                <button
                  type="button"
                  onClick={() => setSearch('')}
                  style={{ position: 'absolute', right: '6px', top: '50%', transform: 'translateY(-50%)', background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', padding: 0 }}
                >
                  <X size={12} />
                </button>
              )}
            </div>
          </div>

          {/* Scrollable Branch List */}
          <div style={{ overflowY: 'auto', maxHeight: '220px', padding: '4px 0' }}>
            {filteredBranches.length > 0 ? (
              filteredBranches.map((b) => {
                const isActive = b === activeBranch;
                return (
                  <div
                    key={b}
                    onClick={() => handleSelect(b)}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      padding: '8px 14px',
                      fontSize: '0.8rem',
                      fontFamily: 'monospace',
                      cursor: 'pointer',
                      background: isActive ? 'rgba(16, 185, 129, 0.15)' : 'transparent',
                      color: isActive ? '#34D399' : '#E2E8F0',
                      borderLeft: isActive ? '3px solid #10B981' : '3px solid transparent',
                      transition: 'background 0.15s ease'
                    }}
                    onMouseEnter={(e) => {
                      if (!isActive) e.currentTarget.style.background = 'rgba(139, 92, 246, 0.15)';
                    }}
                    onMouseLeave={(e) => {
                      if (!isActive) e.currentTarget.style.background = 'transparent';
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', overflow: 'hidden' }}>
                      <GitBranch size={13} color={isActive ? '#10B981' : 'var(--text-muted)'} />
                      <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {b}
                      </span>
                    </div>
                    {isActive && <Check size={14} color="#10B981" />}
                  </div>
                );
              })
            ) : (
              <div style={{ padding: '16px', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.78rem' }}>
                No branches matching "{search}"
              </div>
            )}

            {/* Custom Branch Creation/Selection Option */}
            {search.trim() && !isExactMatch && (
              <div
                onClick={() => handleSelect(search.trim())}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '8px',
                  padding: '8px 14px',
                  fontSize: '0.78rem',
                  fontFamily: 'monospace',
                  cursor: 'pointer',
                  color: 'var(--accent-cyan)',
                  borderTop: '1px dashed rgba(255,255,255,0.1)',
                  background: 'rgba(6, 182, 212, 0.08)'
                }}
                onMouseEnter={(e) => e.currentTarget.style.background = 'rgba(6, 182, 212, 0.15)'}
                onMouseLeave={(e) => e.currentTarget.style.background = 'rgba(6, 182, 212, 0.08)'}
              >
                <Plus size={13} color="var(--accent-cyan)" />
                <span>Target custom branch <strong>'{search.trim()}'</strong></span>
              </div>
            )}
          </div>

          {/* Footer Note */}
          <div style={{ padding: '6px 12px', background: 'rgba(0,0,0,0.4)', borderTop: '1px solid rgba(255,255,255,0.06)', fontSize: '0.7rem', color: 'var(--text-muted)', textAlign: 'right' }}>
            <span>Drift auto-reconciles against selected HEAD</span>
          </div>
        </div>
      )}
    </div>
  );
}
