import React, { useState, useRef, useEffect } from 'react';
import { Search, ChevronDown, Check, AlertTriangle, Layers, X, Server, Cloud } from 'lucide-react';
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
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: '8px',
          background: 'rgba(15, 23, 42, 0.9)',
          backdropFilter: 'blur(12px)',
          border: `1px solid ${isOpen ? '#C084FC' : 'rgba(139, 92, 246, 0.35)'}`,
          borderRadius: '24px',
          padding: '6px 14px',
          color: '#FFFFFF',
          fontSize: '0.78rem',
          fontWeight: 600,
          cursor: 'pointer',
          transition: 'all 0.2s ease',
          boxShadow: isOpen ? '0 0 15px rgba(192, 132, 252, 0.35)' : '0 4px 12px rgba(0, 0, 0, 0.5)',
          whiteSpace: 'nowrap'
        }}
        title="Search & select a cluster"
      >
        <Search size={13} color="#C084FC" />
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
            background: 'rgba(11, 17, 32, 0.98)',
            backdropFilter: 'blur(24px)',
            border: '1px solid rgba(139, 92, 246, 0.6)',
            borderRadius: '16px',
            padding: '12px',
            boxShadow: '0 20px 45px rgba(0, 0, 0, 0.9), 0 0 30px rgba(139, 92, 246, 0.35)',
            zIndex: 999999,
            display: 'flex',
            flexDirection: 'column',
            gap: '10px'
          }}
        >
          {/* Search Input Field */}
          <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
            <Search size={14} style={{ position: 'absolute', left: '10px', color: '#94A3B8' }} />
            <input
              ref={searchInputRef}
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={placeholder}
              style={{
                width: '100%',
                background: '#070A12',
                border: '1px solid rgba(139, 92, 246, 0.3)',
                borderRadius: '8px',
                padding: '7px 28px 7px 32px',
                color: '#FFFFFF',
                fontSize: '0.78rem',
                outline: 'none'
              }}
            />
            {search && (
              <button
                type="button"
                onClick={() => setSearch('')}
                style={{ position: 'absolute', right: '8px', background: 'none', border: 'none', color: '#94A3B8', cursor: 'pointer', padding: 0 }}
              >
                <X size={13} />
              </button>
            )}
          </div>

          {/* Results List */}
          <div style={{ maxHeight: '220px', overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '3px' }}>
            {filteredClusters.length === 0 ? (
              <div style={{ padding: '16px', textAlign: 'center', color: '#94A3B8', fontSize: '0.75rem' }}>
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
                    onClick={() => handleSelect(c)}
                    onMouseEnter={() => setHighlightedIndex(index)}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      padding: '7px 10px',
                      borderRadius: '8px',
                      background: isHighlighted 
                        ? 'rgba(139, 92, 246, 0.25)' 
                        : (isSelected ? 'rgba(139, 92, 246, 0.12)' : 'transparent'),
                      cursor: 'pointer',
                      border: isHighlighted ? '1px solid rgba(192, 132, 252, 0.3)' : '1px solid transparent',
                      transition: 'all 0.12s ease'
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', overflow: 'hidden' }}>
                      <span style={{
                        width: '7px',
                        height: '7px',
                        borderRadius: '50%',
                        flexShrink: 0,
                        background: isOffline ? '#64748B' : (isCrit ? '#EF4444' : (isWarn ? '#F59E0B' : '#10B981')),
                        boxShadow: isCrit ? '0 0 6px #EF4444' : 'none'
                      }} />
                      <div style={{ display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
                        <span style={{ color: '#FFFFFF', fontSize: '0.78rem', fontWeight: 600, textOverflow: 'ellipsis', overflow: 'hidden', whiteSpace: 'nowrap' }}>
                          {c.name}
                        </span>
                        <span style={{ color: '#94A3B8', fontSize: '0.66rem' }}>
                          {c.provider || 'Kubernetes'} • {c.ready_nodes || 0}/{c.total_nodes || 0} Nodes • {c.total_pods || 0} Pods
                        </span>
                      </div>
                    </div>

                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                      {c.problematic_pods_count > 0 && (
                        <span style={{
                          fontSize: '0.62rem',
                          background: '#EF4444',
                          color: '#FFFFFF',
                          padding: '1px 5px',
                          borderRadius: '4px',
                          fontWeight: 800
                        }}>
                          {c.problematic_pods_count} crash
                        </span>
                      )}
                      {isSelected && <Check size={14} color="#C084FC" />}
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
