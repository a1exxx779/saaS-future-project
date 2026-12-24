import React, { useEffect, useRef, useState } from 'react';
import {
  ChevronLeft, Search, Shield, User, LogOut, Volume2, VolumeX,
  Terminal, BookOpen, HelpCircle, FileText, GitBranch, Menu, MoreHorizontal, Bot
} from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { NAV_TOGGLE_ID } from './Sidebar';
import { COPILOT_BUTTON_ID } from './AiChatWindow';

/**
 * The header. On a tablet the tool buttons show icons only; on a phone they move into one "More" menu, a menu
 * button opens the navigation drawer, and search takes its own row. The copilot's button is always here: floating
 * over the page, it covered whatever was under it.
 */
export default function Header({
  user,
  title = 'Fleet Overview',
  viewport = 'desktop',
  navOpen = false,
  onOpenNav,
  clustersCount = 0,
  onBackToOverview,
  onOpenSecurityModal,
  onOpenTerminalModal,
  onOpenDocsModal,
  onOpenSplashTour,
  onOpenGitOpsModal,
  onOpenReportModal,
  onOpenAuthModal,
  copilotOpen = false,
  onToggleCopilot,
  onLogout,
  searchQuery,
  onSearchChange,
  searchInputRef
}) {
  const [soundEnabled, setSoundEnabled] = useState(() => soundFx.soundEnabled);
  const [moreOpen, setMoreOpen] = useState(false);
  const moreRef = useRef(null);
  const isPhone = viewport === 'phone';

  const toggleAudio = () => {
    const newState = soundFx.toggleSound();
    setSoundEnabled(newState);
    if (newState) soundFx.playClick();
  };

  const run = (action) => () => {
    soundFx.playClick();
    action && action();
  };

  // The tool buttons, shown in the header (desktop: icon and label; tablet: icon) or in the phone's "More" menu.
  const opsTools = [
    { key: 'gitops', label: 'GitOps', tip: 'GitOps Drift Sentinel & Continuous Auto-Reconciliation', icon: GitBranch, className: 'gitops-btn', onClick: run(onOpenGitOpsModal) },
    { key: 'reports', label: 'Reports & FinOps', tip: 'Executive fleet reports and FinOps', icon: FileText, className: 'report-btn', onClick: run(onOpenReportModal) },
    { key: 'terminal', label: 'Terminal', tip: 'Open Interactive Kubernetes Web Terminal', icon: Terminal, className: 'terminal-btn', onClick: run(onOpenTerminalModal) },
    { key: 'security', label: 'Security', tip: 'Pod security checks (Pod Security Standards) and image scans', icon: Shield, className: 'security-btn', onClick: run(onOpenSecurityModal) },
  ];
  const docsTool = { key: 'docs', label: 'Docs & Setup', tip: 'Live Cluster Setup Manual & Helm Guides', icon: BookOpen, className: 'docs-btn', onClick: run(onOpenDocsModal) };
  const tourTool = { key: 'tour', label: 'Product tour', tip: 'Welcome Interactive Product Tour', icon: HelpCircle, onClick: run(onOpenSplashTour) };
  const soundLabel = soundEnabled ? 'Mute Sci-Fi Audio FX' : 'Enable Sci-Fi Audio FX';

  // The "More" menu closes on Escape, on a tap outside it, or when the layout leaves phone size.
  useEffect(() => {
    if (!moreOpen) return undefined;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        setMoreOpen(false);
        moreRef.current?.querySelector('.header-more-btn')?.focus();
      }
    };
    const onPointerDown = (e) => {
      if (moreRef.current && !moreRef.current.contains(e.target)) setMoreOpen(false);
    };
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('mousedown', onPointerDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('mousedown', onPointerDown);
    };
  }, [moreOpen]);

  useEffect(() => {
    if (!isPhone) setMoreOpen(false);
  }, [isPhone]);

  const menuItem = (tool) => {
    const Icon = tool.icon;
    return (
      <button
        key={tool.key}
        type="button"
        role="menuitem"
        className="header-more-item"
        onClick={() => {
          setMoreOpen(false);
          tool.onClick();
        }}
      >
        <Icon size={15} aria-hidden="true" />
        <span>{tool.label}</span>
      </button>
    );
  };

  return (
    <header className={`app-header-container header-${viewport}`}>
      {/* 1. Left: navigation and the page title */}
      <div className="header-left">
        {isPhone ? (
          <button
            id={NAV_TOGGLE_ID}
            type="button"
            className="header-icon-btn"
            onClick={() => { soundFx.playClick(); onOpenNav && onOpenNav(); }}
            aria-label="Open navigation"
            aria-controls="app-sidebar"
            aria-expanded={navOpen}
          >
            <Menu size={18} />
          </button>
        ) : (
          <button
            type="button"
            className="header-icon-btn"
            onClick={() => { soundFx.playClick(); onBackToOverview(); }}
            title="Return to Fleet Overview"
            aria-label="Return to Fleet Overview"
          >
            <ChevronLeft size={18} />
          </button>
        )}

        <div className="header-title-group">
          <h1 className="header-title">{title}</h1>
          <div className="header-badge-live">
            <span className="live-dot" />
            <span>{clustersCount} <span className="header-badge-suffix">Clusters Monitored</span></span>
          </div>
        </div>
      </div>

      {/* 2. Global search and the copilot (their own row on a phone) */}
      <div className="header-search-group">
        <div className="header-search-bar">
          <Search size={15} color="var(--text-muted)" />
          <input
            ref={searchInputRef}
            type="text"
            className="header-search-input"
            aria-label="Search clusters, namespaces and pods"
            placeholder={isPhone ? 'Search clusters, pods…' : 'Search clusters, namespaces, pods... (Ctrl+K / ⌘K)'}
            value={searchQuery || ''}
            onChange={(e) => onSearchChange && onSearchChange(e.target.value)}
          />
          <kbd className="header-search-kbd">⌘K</kbd>
        </div>
        <button
          id={COPILOT_BUTTON_ID}
          type="button"
          className="header-copilot-btn"
          onClick={run(onToggleCopilot)}
          aria-expanded={copilotOpen}
          aria-label="AI SRE Copilot"
          title="AI SRE Copilot"
        >
          <Bot size={16} aria-hidden="true" />
          <span className="header-action-label">Copilot</span>
        </button>
      </div>

      {/* 3. Right: tools and profile */}
      <div className="header-actions-wrapper">
        {isPhone ? (
          <div className="header-more" ref={moreRef}>
            <button
              type="button"
              className="header-icon-btn header-more-btn"
              onClick={() => setMoreOpen((v) => !v)}
              aria-label="More tools"
              aria-haspopup="menu"
              aria-expanded={moreOpen}
            >
              <MoreHorizontal size={18} />
            </button>
            {moreOpen && (
              <div className="header-more-menu" role="menu" aria-label="More tools">
                {opsTools.map(menuItem)}
                {menuItem(docsTool)}
                {menuItem(tourTool)}
                {menuItem({ key: 'sound', label: soundLabel, icon: soundEnabled ? Volume2 : VolumeX, onClick: toggleAudio })}
              </div>
            )}
          </div>
        ) : (
          <>
            <div className="header-btn-group ops-group">
              {opsTools.map((tool) => {
                const Icon = tool.icon;
                return (
                  <button
                    key={tool.key}
                    type="button"
                    className={`header-action-btn ${tool.className}`}
                    onClick={tool.onClick}
                    title={tool.tip}
                    aria-label={tool.label}
                  >
                    <Icon size={14} aria-hidden="true" />
                    <span className="header-action-label">{tool.label}</span>
                  </button>
                );
              })}
            </div>

            <div className="header-btn-group guide-group">
              <button
                type="button"
                className={`header-action-btn ${docsTool.className}`}
                onClick={docsTool.onClick}
                title={docsTool.tip}
                aria-label={docsTool.label}
              >
                <BookOpen size={14} aria-hidden="true" />
                <span className="header-action-label">{docsTool.label}</span>
              </button>

              <button type="button" className="header-icon-btn" onClick={tourTool.onClick} title={tourTool.tip} aria-label={tourTool.tip}>
                <HelpCircle size={15} />
              </button>

              <button
                type="button"
                className={`header-icon-btn header-sound-btn ${soundEnabled ? 'is-on' : ''}`}
                onClick={toggleAudio}
                aria-pressed={soundEnabled}
                aria-label={soundLabel}
                title={soundLabel}
              >
                {soundEnabled ? <Volume2 size={15} /> : <VolumeX size={15} />}
              </button>
            </div>
          </>
        )}

        <div className="header-btn-group cta-group">
          {user ? (
            <div className="header-user-pill">
              <User size={14} color="var(--accent-cyan)" aria-hidden="true" />
              <span className="header-user-name">{user.full_name || user.email || 'Operator'}</span>
              <button
                type="button"
                onClick={() => { soundFx.playClick(); onLogout(); }}
                className="header-logout-btn"
                title="Sign Out"
                aria-label="Sign Out"
              >
                <LogOut size={13} />
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="header-signin-btn"
              onClick={() => { soundFx.playClick(); onOpenAuthModal(); }}
              title="Sign In to ZELQORA Account"
            >
              <User size={14} />
              <span>Sign In</span>
            </button>
          )}
        </div>
      </div>
    </header>
  );
}
