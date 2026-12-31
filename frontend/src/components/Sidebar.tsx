import React, { useEffect, useRef } from 'react';
import type { MouseEvent as ReactMouseEvent } from 'react';
import { Activity, ShieldCheck, ShieldAlert, PanelLeftClose, PanelLeftOpen, X } from 'lucide-react';
import useSystemStatus from '../hooks/useSystemStatus';
import { entryOf, NAV_MENU, pagePath } from '../navigation';
import { isPlainClick } from '../utils/plainClick';
import type { NavCounts } from '../hooks/useNavCounts';

export const NAV_TOGGLE_ID = 'app-nav-toggle';

export interface SidebarProps {
  activeTab: string;
  setActiveTab: (id: string) => void;
  mode?: 'full' | 'rail' | 'drawer';
  open?: boolean;
  onClose?: () => void;
  onToggleCollapsed?: () => void;
  counts?: NavCounts;
}

/**
 * The app's navigation.
 * - mode "full": the 240 px sidebar; on desktop `onToggleCollapsed` shrinks it to the rail.
 * - mode "rail": icons only (tablets, or collapsed on desktop); each entry keeps its name for tooltips and screen readers.
 * - mode "drawer": phones; hidden until `open`, then an overlay that closes on navigation, Escape or a tap outside.
 */
export default function Sidebar({ activeTab, setActiveTab, mode = 'full', open = false, onClose, onToggleCollapsed, counts = {} }: SidebarProps) {
  const { version, ready, loaded } = useSystemStatus();
  const statusTone = !loaded ? 'is-checking' : ready ? 'is-ready' : 'is-down';
  const statusText = !loaded ? 'Checking backend…' : ready ? 'Backend ready' : 'Backend not ready';
  const StatusIcon = loaded && !ready ? ShieldAlert : ShieldCheck;
  const isRail = mode === 'rail';
  const isDrawer = mode === 'drawer';
  const current = entryOf(activeTab);
  const navRef = useRef<HTMLElement>(null);

  // An open drawer takes the focus, closes on Escape and hands the focus back to the menu button.
  useEffect(() => {
    if (!isDrawer || !open) return undefined;
    const target = navRef.current?.querySelector<HTMLElement>('.sidebar-item.active') || navRef.current?.querySelector<HTMLElement>('.sidebar-item');
    target?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose?.();
        document.getElementById(NAV_TOGGLE_ID)?.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [isDrawer, open, onClose]);

  // On a low screen the list scrolls: keep the current page's entry in view.
  useEffect(() => {
    navRef.current?.querySelector('.sidebar-item.active')?.scrollIntoView?.({ block: 'nearest' });
  }, [activeTab, mode]);

  const navigate = (e: ReactMouseEvent, id: string) => {
    if (!isPlainClick(e)) return;
    e.preventDefault();
    setActiveTab(id);
    if (isDrawer) onClose?.();
  };

  const classes = ['app-sidebar', `sidebar-${mode}`, isDrawer && open ? 'is-open' : ''].filter(Boolean).join(' ');

  return (
    <aside
      id="app-sidebar"
      className={classes}
      aria-label="Main navigation"
      aria-hidden={isDrawer && !open ? true : undefined}
    >
      <div className="sidebar-top">
        <div className="sidebar-brand">
          <div className="sidebar-logo">
            <Activity size={20} color="var(--accent)" />
          </div>
          <h2 className="sidebar-brand-name sidebar-label">ZELQORA</h2>
          {isDrawer && (
            <button type="button" className="header-icon-btn sidebar-close-btn" onClick={onClose} aria-label="Close navigation">
              <X size={16} />
            </button>
          )}
        </div>

        <nav className="sidebar-menu" aria-label="Pages" ref={navRef}>
          <ul>
            {NAV_MENU.map((entry) => {
              const { id, icon: Icon } = entry.pages[0];
              const isActive = entry === current;
              const count = counts[id];
              return (
                <li key={id} className={entry.apart ? 'is-apart' : undefined}>
                  <a
                    href={pagePath(id)}
                    tabIndex={isDrawer && !open ? -1 : undefined}
                    // On another page of the entry, the tab above the page is the current one.
                    aria-current={isActive ? (activeTab === id ? 'page' : 'true') : undefined}
                    title={isRail ? [entry.title, count?.note].filter(Boolean).join(', ') : undefined}
                    className={`sidebar-item ${isActive ? 'active' : ''}`}
                    onClick={(e) => navigate(e, id)}
                  >
                    <Icon size={18} aria-hidden="true" />
                    <span className="sidebar-label">{entry.title}</span>
                    {count && (
                      <>
                        <span className="sidebar-count" aria-hidden="true">{count.text}</span>
                        <span className="zq-visually-hidden"> ({count.note})</span>
                      </>
                    )}
                  </a>
                </li>
              );
            })}
          </ul>
        </nav>
      </div>

      <div className="sidebar-bottom">
        {/* In the rail only the icon shows; the text stays for screen readers and the tooltip. */}
        <div className="sidebar-footer" title={isRail ? statusText : undefined}>
          <div role="status" className={`sidebar-status ${statusTone}`}>
            <StatusIcon size={14} aria-hidden="true" />
            <span className="sidebar-label">{statusText}</span>
          </div>
          <div className="sidebar-version sidebar-label">ZELQORA {version ? `v${version}` : ''}</div>
        </div>
        {onToggleCollapsed && (
          <button
            type="button"
            className="header-icon-btn"
            onClick={onToggleCollapsed}
            aria-label={isRail ? 'Expand sidebar' : 'Collapse sidebar'}
            title={isRail ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {isRail ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
          </button>
        )}
      </div>
    </aside>
  );
}
