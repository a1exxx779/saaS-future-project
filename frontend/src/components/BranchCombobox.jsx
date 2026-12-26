import React, { useState, useRef, useEffect } from 'react';
import { GitBranch, Search, Check, ChevronDown, Plus, X } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { activatableProps } from '../utils/a11y';

/** Someone pasting a repository's address here wants another repository, not a branch. */
const REPO_ADDRESS = /^(?:[a-z][a-z0-9+.-]*:\/\/|git@|(?:www\.)?(?:github|gitlab|bitbucket)\.(?:com|org)\/)/i;

/** @param {{ activeBranch: string, availableBranches?: string[], onSelectBranch: (branch: string) => void }} props */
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

  const isAddress = REPO_ADDRESS.test(search.trim());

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
      className="zq-branch"
    >
      {/* Trigger Button */}
      <button
        type="button"
        onClick={() => {
          soundFx.playClick();
          setIsOpen(!isOpen);
        }}
        aria-haspopup="true"
        aria-expanded={isOpen}
        className="zq-branch-trigger"
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: '8px',
          background: 'var(--color-ink-700)',
          border: `1px solid ${isOpen ? 'var(--color-emerald-500)' : 'rgba(var(--rgb-violet-500), 0.4)'}`,
          borderRadius: 'var(--radius-sm)',
          color: 'var(--color-emerald-400)',
          padding: '6px 12px',
          fontSize: 'var(--text-xs)',
          fontFamily: 'var(--font-mono)',
          fontWeight: 700,
          cursor: 'pointer',
          transition: 'all 0.2s ease'
        }}
      >
        <GitBranch size={15} color="var(--accent-cyan)" />
        <span className="zq-branch-name">{activeBranch || 'select-branch'}</span>
        <ChevronDown size={14} color="var(--text-muted)" style={{ transform: isOpen ? 'rotate(180deg)' : 'none', transition: 'transform 0.2s' }} />
      </button>

      {/* Dropdown Popover */}
      {isOpen && (
        <div className="zq-branch-menu" style={{
          maxHeight: '340px',
          background: 'var(--color-ink-700)',
          border: '1px solid rgba(var(--rgb-violet-500), 0.4)',
          borderRadius: 'var(--radius-lg)',
          boxShadow: '0 10px 30px rgba(var(--rgb-black), 0.7)',
          zIndex: 1000,
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden'
        }}>
          {/* Header with Search Box */}
          <div style={{ padding: '10px 12px', borderBottom: '1px solid rgba(var(--rgb-white), 0.08)', background: 'rgba(var(--rgb-black), 0.3)' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '6px' }}>
              <span style={{ fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.05em', fontWeight: 700 }}>
                Switch Target Branch
              </span>
              <span style={{ fontSize: 'var(--text-2xs)', color: 'var(--accent-cyan)', background: 'rgba(var(--rgb-cyan-500), 0.15)', padding: '1px 6px', borderRadius: 'var(--radius-sm)' }}>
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
                onKeyDown={(e) => {
                  // Enter picks the first matching branch, or targets the typed name when none matches.
                  if (e.key !== 'Enter' || !search.trim()) return;
                  e.preventDefault();
                  if (!isAddress) handleSelect(filteredBranches[0] ?? search.trim());
                }}
                aria-label="Search branches"
                placeholder="Search or jump to branch..."
                style={{
                  width: '100%',
                  padding: '6px 26px 6px 28px',
                  background: 'rgba(var(--rgb-black), 0.5)',
                  border: '1px solid rgba(var(--rgb-violet-500), 0.3)',
                  borderRadius: 'var(--radius-sm)',
                  color: 'var(--color-white)',
                  fontSize: 'var(--text-xs)',
                  outline: 'none',
                  fontFamily: 'var(--font-mono)'
                }}
              />
              {search && (
                <button
                  type="button"
                  onClick={() => setSearch('')}
                  aria-label="Clear search"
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
                    {...activatableProps(() => handleSelect(b))}
                    aria-current={isActive ? 'true' : undefined}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      padding: '8px 14px',
                      fontSize: 'var(--text-xs)',
                      fontFamily: 'var(--font-mono)',
                      cursor: 'pointer',
                      background: isActive ? 'rgba(var(--rgb-emerald-500), 0.15)' : 'transparent',
                      color: isActive ? 'var(--color-emerald-400)' : 'var(--color-slate-200)',
                      borderLeft: isActive ? '3px solid var(--color-emerald-500)' : '3px solid transparent',
                      transition: 'background 0.15s ease'
                    }}
                    onMouseEnter={(e) => {
                      if (!isActive) e.currentTarget.style.background = 'rgba(var(--rgb-violet-500), 0.15)';
                    }}
                    onMouseLeave={(e) => {
                      if (!isActive) e.currentTarget.style.background = 'transparent';
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', overflow: 'hidden' }}>
                      <GitBranch size={13} color={isActive ? 'var(--color-emerald-500)' : 'var(--text-muted)'} />
                      <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {b}
                      </span>
                    </div>
                    {isActive && <Check size={14} color="var(--color-emerald-500)" />}
                  </div>
                );
              })
            ) : (
              <div style={{ padding: '16px', textAlign: 'center', color: 'var(--text-muted)', fontSize: 'var(--text-xs)' }}>
                {isAddress
                  ? 'This is a repository address, not a branch. An admin can connect it with “Change repository”.'
                  : `No branches matching "${search}"`}
              </div>
            )}

            {/* Custom Branch Creation/Selection Option */}
            {search.trim() && !isExactMatch && !isAddress && (
              <div
                {...activatableProps(() => handleSelect(search.trim()))}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '8px',
                  padding: '8px 14px',
                  fontSize: 'var(--text-xs)',
                  fontFamily: 'var(--font-mono)',
                  cursor: 'pointer',
                  color: 'var(--accent-cyan)',
                  borderTop: '1px dashed rgba(var(--rgb-white), 0.1)',
                  background: 'rgba(var(--rgb-cyan-500), 0.08)'
                }}
                onMouseEnter={(e) => e.currentTarget.style.background = 'rgba(var(--rgb-cyan-500), 0.15)'}
                onMouseLeave={(e) => e.currentTarget.style.background = 'rgba(var(--rgb-cyan-500), 0.08)'}
              >
                <Plus size={13} color="var(--accent-cyan)" />
                <span>Target custom branch <strong>'{search.trim()}'</strong></span>
              </div>
            )}
          </div>

          {/* Footer Note */}
          <div style={{ padding: '6px 12px', background: 'rgba(var(--rgb-black), 0.4)', borderTop: '1px solid rgba(var(--rgb-white), 0.06)', fontSize: 'var(--text-2xs)', color: 'var(--text-muted)', textAlign: 'right' }}>
            <span>Drift auto-reconciles against selected HEAD</span>
          </div>
        </div>
      )}
    </div>
  );
}
