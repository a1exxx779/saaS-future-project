import React, { useEffect, useRef, useState } from 'react';
import {
  Search, Shield, User, LogOut, Volume2, VolumeX, Terminal, BookOpen, HelpCircle, Keyboard, Menu, MoreHorizontal, Bot, Compass,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import { hasRole } from '../utils/roles';
import { NAV_TOGGLE_ID } from './Sidebar';
import { COPILOT_BUTTON_ID } from '../utils/copilotView';
import type { Viewport } from '../hooks/useViewport';
import type { UserResponse } from '../types/api';

const PALETTE_KEYS = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘K' : 'Ctrl K';

export interface HeaderProps {
  user?: UserResponse | null;
  title?: string;
  searchable?: boolean;
  viewport?: Viewport;
  navOpen?: boolean;
  onOpenNav?: () => void;
  onOpenSecurityModal?: () => void;
  onOpenTerminalModal?: () => void;
  onOpenDocsModal?: () => void;
  onOpenSplashTour?: () => void;
  /** The list of keys. A phone doesn't offer it. */
  onOpenShortcuts?: () => void;
  onOpenAuthModal?: () => void;
  copilotOpen?: boolean;
  onToggleCopilot?: () => void;
  onLogout?: () => void;
  searchQuery?: string;
  onSearchChange?: (query: string) => void;
  onOpenPalette?: () => void;
}

interface HeaderTool {
  key: string;
  label: string;
  tip?: string;
  icon: LucideIcon;
  onClick: () => void;
}

/**
 * The header: the page title, search with the command palette's button, the copilot, and the tools that have no page in the menu. Setup guide, tour and
 * sounds are in the "More" menu. On a page without a list the search box is one button that opens the palette. On a tablet the tool buttons show icons only; on a phone they are in "More" too, a
 * menu button opens the navigation drawer, and search takes its own row. The copilot's button is always here:
 * floating over the page, it covered whatever was under it.
 */
export default function Header({
  user,
  title = 'Overview',
  searchable = true,
  viewport = 'desktop',
  navOpen = false,
  onOpenNav,
  onOpenSecurityModal,
  onOpenTerminalModal,
  onOpenDocsModal,
  onOpenSplashTour,
  onOpenShortcuts,
  onOpenAuthModal,
  copilotOpen = false,
  onToggleCopilot,
  onLogout,
  searchQuery,
  onSearchChange,
  onOpenPalette
}: HeaderProps) {
  const [soundEnabled, setSoundEnabled] = useState(() => soundFx.soundEnabled);
  const [moreOpen, setMoreOpen] = useState(false);
  const moreRef = useRef<HTMLDivElement>(null);
  const isPhone = viewport === 'phone';

  const toggleAudio = () => {
    const newState = soundFx.toggleSound();
    setSoundEnabled(newState);
    if (newState) soundFx.playClick();
  };

  const run = (action?: () => void) => () => {
    soundFx.playClick();
    action?.();
  };

  // Beside the search, or on a phone in the "More" menu. The server lets only admins use the terminal.
  const tools: HeaderTool[] = [
    ...(hasRole(user, 'admin')
      ? [{ key: 'terminal', label: 'Terminal', tip: 'Open the fleet terminal (Ctrl+B)', icon: Terminal, onClick: run(onOpenTerminalModal) }]
      : []),
    { key: 'security', label: 'Security', tip: 'Pod security checks (Pod Security Standards) and image scans', icon: Shield, onClick: run(onOpenSecurityModal) },
  ];
  const moreTools: HeaderTool[] = [
    ...(isPhone ? tools : []),
    { key: 'docs', label: 'Setup guide', icon: BookOpen, onClick: run(onOpenDocsModal) },
    { key: 'tour', label: 'Product tour', icon: HelpCircle, onClick: run(onOpenSplashTour) },
    ...(onOpenShortcuts && !isPhone ? [{ key: 'shortcuts', label: 'Keyboard shortcuts', icon: Keyboard, onClick: run(onOpenShortcuts) }] : []),
    { key: 'sound', label: soundEnabled ? 'Turn sounds off' : 'Turn sounds on', icon: soundEnabled ? Volume2 : VolumeX, onClick: toggleAudio },
  ];

  // The "More" menu takes the focus and moves it with the arrow keys. It closes on Escape, Tab or a tap outside it.
  useEffect(() => {
    if (!moreOpen) return undefined;
    const items = [...(moreRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])];
    items[0]?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      const at = items.indexOf(document.activeElement as HTMLElement);
      const moves: Record<string, number | undefined> = {
        ArrowDown: (at + 1) % items.length, ArrowUp: (at <= 0 ? items.length : at) - 1, Home: 0, End: items.length - 1,
      };
      const next = moves[e.key];
      if (next !== undefined) {
        e.preventDefault();
        items[next].focus();
      } else if (e.key === 'Escape' || e.key === 'Tab') {
        setMoreOpen(false);
        if (e.key === 'Escape') moreRef.current?.querySelector<HTMLElement>('.header-more-btn')?.focus();
      }
    };
    const onPointerDown = (e: MouseEvent) => {
      if (moreRef.current && !moreRef.current.contains(e.target as Node)) setMoreOpen(false);
    };
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('mousedown', onPointerDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('mousedown', onPointerDown);
    };
  }, [moreOpen]);

  useEffect(() => {
    setMoreOpen(false);
  }, [isPhone]);

  const menuItem = (tool: HeaderTool) => {
    const Icon = tool.icon;
    return (
      <button
        key={tool.key}
        type="button"
        role="menuitem"
        className="header-more-item"
        onClick={() => {
          moreRef.current?.querySelector<HTMLElement>('.header-more-btn')?.focus(); // where a dialog hands the focus back to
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
        {isPhone && (
          <button
            id={NAV_TOGGLE_ID}
            type="button"
            className="header-icon-btn"
            onClick={() => { soundFx.playClick(); onOpenNav?.(); }}
            aria-label="Open navigation"
            aria-controls="app-sidebar"
            aria-expanded={navOpen}
          >
            <Menu size={18} />
          </button>
        )}
        <h1 className="header-title">{title}</h1>
      </div>

      {/* 2. Global search and the copilot (their own row on a phone) */}
      <div className="header-search-group">
        {searchable ? (<div className="header-search-bar">
          <Search size={15} color="var(--text-muted)" />
          <input
            type="text"
            className="header-search-input"
            aria-label="Search clusters, namespaces and pods"
            placeholder={viewport === 'desktop' ? 'Search clusters, namespaces, pods…' : 'Search clusters, pods…'}
            value={searchQuery || ''}
            onChange={(e) => onSearchChange?.(e.target.value)}
          />
          <button
            type="button"
            className="header-palette-btn"
            onClick={run(onOpenPalette)}
            aria-haspopup="dialog"
            title={`Go to a page or cluster (${PALETTE_KEYS})`}
          >
            <Compass size={16} aria-hidden="true" />
            <span className="zq-visually-hidden">Go to a page or cluster</span>{' '}
            <kbd>{PALETTE_KEYS}</kbd>
          </button>
        </div>) : (
          <button type="button" className="header-search-bar header-goto-btn" onClick={run(onOpenPalette)} aria-haspopup="dialog">
            <Compass size={16} aria-hidden="true" />
            <span>Go to a page or cluster</span>{' '}
            <kbd>{PALETTE_KEYS}</kbd>
          </button>
        )}
        <button
          id={COPILOT_BUTTON_ID}
          type="button"
          className="header-copilot-btn"
          onClick={run(onToggleCopilot)}
          aria-expanded={copilotOpen}
          aria-label="Copilot"
          title="Copilot"
        >
          <Bot size={16} aria-hidden="true" />
          <span className="header-action-label">Copilot</span>
        </button>
      </div>

      {/* 3. Right: tools and profile */}
      <div className="header-actions-wrapper">
        {!isPhone && tools.map((tool) => {
          const Icon = tool.icon;
          return (
            <button key={tool.key} type="button" className="header-action-btn" onClick={tool.onClick} title={tool.tip} aria-label={tool.label}>
              <Icon size={15} aria-hidden="true" />
              <span className="header-action-label">{tool.label}</span>
            </button>
          );
        })}

        <div className="header-more" ref={moreRef}>
          <button
            type="button"
            className="header-icon-btn header-more-btn"
            onClick={() => setMoreOpen((v) => !v)}
            aria-label="More tools"
            title="More tools"
            aria-haspopup="menu"
            aria-expanded={moreOpen}
          >
            <MoreHorizontal size={18} />
          </button>
          {moreOpen && (
            <div className="header-more-menu" role="menu" aria-label="More tools">
              {moreTools.map(menuItem)}
            </div>
          )}
        </div>

        {user ? (
          <div className="header-user-pill">
            <User size={14} color="var(--accent-cyan)" aria-hidden="true" />
            <span className="header-user-name">{user.full_name || user.email || 'Operator'}</span>
            <button
              type="button"
              onClick={() => { soundFx.playClick(); onLogout?.(); }}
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
            onClick={() => { soundFx.playClick(); onOpenAuthModal?.(); }}
            title="Sign In to ZELQORA Account"
          >
            <User size={14} />
            <span>Sign In</span>
          </button>
        )}
      </div>
    </header>
  );
}
