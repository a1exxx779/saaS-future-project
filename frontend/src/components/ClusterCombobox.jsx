import React, { useState, useRef, useEffect, useId } from 'react';
import { Search, ChevronDown, Check, X } from 'lucide-react';
import { soundFx } from '../utils/audioFx';

export default function ClusterCombobox({
  clusters = [],
  selectedCluster = null,
  onSelectCluster,
  placeholder = "Search clusters...",
  align = "bottom" // "bottom" | "top"
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [highlightedIndex, setHighlightedIndex] = useState(0);
  const dropdownRef = useRef(null);
  const searchInputRef = useRef(null);
  const listboxId = useId();
  const optionId = (index) => `${listboxId}-option-${index}`;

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

  // Filter clusters by name, provider, status, or incident description
  const filteredClusters = clusters.filter((c) => {
    if (!search.trim()) return true;
    const query = search.toLowerCase().trim();
    const nameMatch = (c.name || '').toLowerCase().includes(query);
    const providerMatch = (c.provider || '').toLowerCase().includes(query);
    const statusMatch = (c.overall_status || '').toLowerCase().includes(query);
    const idMatch = (c.cluster_id || c.id || '').toLowerCase().includes(query);
    return nameMatch || providerMatch || statusMatch || idMatch;
  });

  // Reset highlight index on filter change
  useEffect(() => {
    setHighlightedIndex(0);
  }, [search]);

  // Keyboard navigation within dropdown
  const handleKeyDown = (e) => {
    if (!isOpen) {
      if (e.key === 'Enter' || e.key === 'ArrowDown') {
        e.preventDefault();
        setIsOpen(true);
      }
      return;
    }

    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setHighlightedIndex((prev) => (prev + 1) % (filteredClusters.length || 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setHighlightedIndex((prev) => (prev <= 0 ? (filteredClusters.length - 1) : prev - 1));
    } else if (e.key === 'Enter' && filteredClusters.length > 0) {
      e.preventDefault();
      handleSelect(filteredClusters[highlightedIndex]);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      setIsOpen(false);
    }
  };

  const handleSelect = (cluster) => {
    soundFx.playOrbitPing();
    if (onSelectCluster) {
      onSelectCluster(cluster);
    }
    setIsOpen(false);
    setSearch('');
  };

  return (
    <div ref={dropdownRef} style={{ position: 'relative', display: 'inline-block' }}>
      {/* Trigger Button */}
      <button
        type="button"
        onClick={() => {
          soundFx.playClick();
          setIsOpen(!isOpen);
        }}
        onKeyDown={handleKeyDown}
        aria-haspopup="listbox"
        aria-expanded={isOpen}
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: '8px',
          background: 'rgba(var(--rgb-slate-900), 0.9)',
          backdropFilter: 'blur(12px)',
          border: `1px solid ${isOpen ? 'var(--color-purple-400)' : 'rgba(var(--rgb-violet-500), 0.35)'}`,
          borderRadius: '24px',
          padding: '6px 14px',
          color: 'var(--color-white)',
          fontSize: '0.78rem',
          fontWeight: 600,
          cursor: 'pointer',
          transition: 'all 0.2s ease',
          boxShadow: isOpen ? '0 0 15px rgba(var(--rgb-purple-400), 0.35)' : '0 4px 12px rgba(var(--rgb-black), 0.5)',
          whiteSpace: 'nowrap'
        }}
        title="Search & select a cluster"
      >
        <Search size={13} color="var(--color-purple-400)" />
        <span>
          {selectedCluster ? selectedCluster.name : `Select Cluster (${clusters.length})`}
        </span>
        <ChevronDown size={13} style={{ transform: isOpen ? 'rotate(180deg)' : 'none', transition: 'transform 0.2s ease', color: 'var(--text-muted)' }} />
      </button>

      {/* Search & Selection Dropdown Menu */}
      {isOpen && (
        <div
          style={{
            position: 'absolute',
            [align === 'top' ? 'bottom' : 'top']: 'calc(100% + 10px)',
            left: align === 'top' ? '50%' : 0,
            transform: align === 'top' ? 'translateX(-50%)' : 'none',
            width: '340px',
            maxWidth: '90vw',
            background: 'rgba(var(--rgb-ink-700), 0.98)',
            backdropFilter: 'blur(24px)',
            border: '1px solid rgba(var(--rgb-violet-500), 0.6)',
            borderRadius: '16px',
            padding: '12px',
            boxShadow: '0 20px 45px rgba(var(--rgb-black), 0.9), 0 0 30px rgba(var(--rgb-violet-500), 0.35)',
            zIndex: 999999,
            display: 'flex',
            flexDirection: 'column',
            gap: '10px'
          }}
        >
          {/* Search Input Field */}
          <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
            <Search size={14} style={{ position: 'absolute', left: '10px', color: 'var(--color-slate-400)' }} />
            <input
              ref={searchInputRef}
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={placeholder}
              role="combobox"
              aria-label="Search clusters"
              aria-autocomplete="list"
              aria-expanded={isOpen}
              aria-controls={listboxId}
              aria-activedescendant={filteredClusters.length > 0 ? optionId(highlightedIndex) : undefined}
              style={{
                width: '100%',
                background: 'var(--color-ink-950)',
                border: '1px solid rgba(var(--rgb-violet-500), 0.3)',
                borderRadius: '8px',
                padding: '7px 28px 7px 32px',
                color: 'var(--color-white)',
                fontSize: '0.78rem',
                outline: 'none'
              }}
            />
            {search && (
              <button
                type="button"
                onClick={() => setSearch('')}
                aria-label="Clear search"
                style={{ position: 'absolute', right: '8px', background: 'none', border: 'none', color: 'var(--color-slate-400)', cursor: 'pointer', padding: 0 }}
              >
                <X size={13} />
              </button>
            )}
          </div>

          {/* Results List */}
          <div id={listboxId} role="listbox" aria-label="Clusters" style={{ maxHeight: '220px', overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '3px' }}>
            {filteredClusters.length === 0 ? (
              <div style={{ padding: '16px', textAlign: 'center', color: 'var(--color-slate-400)', fontSize: '0.75rem' }}>
                No clusters matching "{search}"
              </div>
            ) : (
              filteredClusters.map((c, index) => {
                const isSelected = selectedCluster && (selectedCluster.cluster_id || selectedCluster.name) === (c.cluster_id || c.name);
                const isHighlighted = index === highlightedIndex;
                const isOffline = c.overall_status === 'Offline';
                const isCrit = !isOffline && (c.overall_status === 'Critical' || (c.problematic_pods_count || 0) > 2);
                const isWarn = !isOffline && (c.overall_status === 'Warning' || (c.problematic_pods_count || 0) > 0);

                return (
                  <div
                    key={c.cluster_id || c.name}
                    id={optionId(index)}
                    role="option"
                    aria-selected={Boolean(isSelected)}
                    onClick={() => handleSelect(c)}
                    onMouseEnter={() => setHighlightedIndex(index)}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      padding: '7px 10px',
                      borderRadius: '8px',
                      background: isHighlighted 
                        ? 'rgba(var(--rgb-violet-500), 0.25)' 
                        : (isSelected ? 'rgba(var(--rgb-violet-500), 0.12)' : 'transparent'),
                      cursor: 'pointer',
                      border: isHighlighted ? '1px solid rgba(var(--rgb-purple-400), 0.3)' : '1px solid transparent',
                      transition: 'all 0.12s ease'
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', overflow: 'hidden' }}>
                      <span style={{
                        width: '7px',
                        height: '7px',
                        borderRadius: '50%',
                        flexShrink: 0,
                        background: isOffline ? 'var(--color-slate-500)' : (isCrit ? 'var(--color-red-500)' : (isWarn ? 'var(--color-amber-500)' : 'var(--color-emerald-500)')),
                        boxShadow: isCrit ? '0 0 6px var(--color-red-500)' : 'none'
                      }} />
                      <div style={{ display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
                        <span style={{ color: 'var(--color-white)', fontSize: '0.78rem', fontWeight: 600, textOverflow: 'ellipsis', overflow: 'hidden', whiteSpace: 'nowrap' }}>
                          {c.name}
                        </span>
                        <span style={{ color: 'var(--color-slate-400)', fontSize: '0.66rem' }}>
                          {c.provider || 'Kubernetes'} • {c.ready_nodes || 0}/{c.total_nodes || 0} Nodes • {c.total_pods || 0} Pods
                        </span>
                      </div>
                    </div>

                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                      {c.problematic_pods_count > 0 && (
                        <span style={{
                          fontSize: '0.62rem',
                          background: 'var(--color-red-500)',
                          color: 'var(--color-white)',
                          padding: '1px 5px',
                          borderRadius: '4px',
                          fontWeight: 800
                        }}>
                          {c.problematic_pods_count} crash
                        </span>
                      )}
                      {isSelected && <Check size={14} color="var(--color-purple-400)" />}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
