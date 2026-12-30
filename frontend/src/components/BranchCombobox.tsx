import React, { useState, useRef, useEffect } from 'react';
import { GitBranch, Check, ChevronDown, Plus } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { activatableProps } from '../utils/a11y';
import { count } from '../utils/words';

/** Someone pasting a repository's address here wants another repository, not a branch. */
const REPO_ADDRESS = /^(?:[a-z][a-z0-9+.-]*:\/\/|git@|(?:www\.)?(?:github|gitlab|bitbucket)\.(?:com|org)\/)/i;

export interface BranchComboboxProps {
  activeBranch: string;
  availableBranches?: string[];
  onSelectBranch: (branch: string) => void;
}

export default function BranchCombobox({
  activeBranch,
  availableBranches = [],
  onSelectBranch
}: BranchComboboxProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [search, setSearch] = useState('');
  const dropdownRef = useRef<HTMLDivElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);

  // Close dropdown on outside click
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target as Node)) {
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

  const handleSelect = (branch: string) => {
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
      <button
        type="button"
        onClick={() => {
          soundFx.playClick();
          setIsOpen(!isOpen);
        }}
        aria-haspopup="true"
        aria-expanded={isOpen}
        className="btn btn-secondary zq-branch-trigger"
      >
        <GitBranch size={15} aria-hidden="true" />
        <span className="zq-branch-name">{activeBranch || 'Choose a branch'}</span>
        <ChevronDown size={14} aria-hidden="true" />
      </button>

      {isOpen && (
        <div className="zq-branch-menu">
          <div className="zq-branch-search">
            <div className="zq-between">
              <strong>Compare with</strong>
              <span>{count(availableBranches.length, 'branch', 'branches')}</span>
            </div>
            <input
              ref={searchInputRef}
              type="search"
              className="form-input"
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
            />
          </div>

          <div className="zq-branch-list">
            {filteredBranches.map((b) => (
              <div key={b} {...activatableProps(() => handleSelect(b))} aria-current={b === activeBranch ? 'true' : undefined} className="zq-branch-option">
                <GitBranch size={13} aria-hidden="true" />
                <span className="zq-branch-name">{b}</span>
                {b === activeBranch && <Check size={14} aria-hidden="true" />}
              </div>
            ))}
            {filteredBranches.length === 0 && (
              <p>
                {isAddress
                  ? 'This is a repository address, not a branch. An admin can connect it with “Connect another repository”.'
                  : `No branches matching "${search}"`}
              </p>
            )}
            {search.trim() && !isExactMatch && !isAddress && (
              <div {...activatableProps(() => handleSelect(search.trim()))} className="zq-branch-option">
                <Plus size={13} aria-hidden="true" />
                <span className="zq-branch-name">Compare with <strong>{search.trim()}</strong></span>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
