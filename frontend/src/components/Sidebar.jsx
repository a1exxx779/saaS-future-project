import React, { useEffect, useRef } from 'react';
import { Activity, ShieldCheck, ShieldAlert, PanelLeftClose, PanelLeftOpen, X } from 'lucide-react';
import useSystemStatus from '../hooks/useSystemStatus';
import { NAV_ITEMS } from '../navigation';

export const NAV_TOGGLE_ID = 'app-nav-toggle';

/**
 * The app's navigation.
 * - mode "full": the 240 px sidebar; on desktop `onToggleCollapsed` shrinks it to the rail.
 * - mode "rail": icons only (tablets, or collapsed on desktop); each entry keeps its name for tooltips and screen readers.
 * - mode "drawer": phones; hidden until `open`, then an overlay that closes on navigation, Escape or a tap outside.
 *
 * @param {{
 *   activeTab: string,
 *   setActiveTab: (id: string) => void,
 *   mode?: 'full' | 'rail' | 'drawer',
 *   open?: boolean,
 *   onClose?: () => void,
 *   onToggleCollapsed?: () => void,
 * }} props
 */
export default function Sidebar({ activeTab, setActiveTab, mode = 'full', open = false, onClose, onToggleCollapsed }) {
  const { version, ready, loaded } = useSystemStatus();
  const statusTone = !loaded ? 'is-checking' : ready ? 'is-ready' : 'is-down';
  const statusText = !loaded ? 'Checking backend…' : ready ? 'Backend ready' : 'Backend not ready';
  const StatusIcon = loaded && !ready ? ShieldAlert : ShieldCheck;
  const isRail = mode === 'rail';
  const isDrawer = mode === 'drawer';
  const navRef = useRef(null);

  // An open drawer takes the focus, closes on Escape and hands the focus back to the menu button.
  useEffect(() => {
    if (!isDrawer || !open) return undefined;
    const target = navRef.current?.querySelector('.sidebar-item.active') || navRef.current?.querySelector('.sidebar-item');
    target?.focus();
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose?.();
        document.getElementById(NAV_TOGGLE_ID)?.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [isDrawer, open, onClose]);

  const navigate = (id) => {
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
            <Activity size={20} color="var(--color-white)" />
          </div>
          <h2 className="sidebar-brand-name sidebar-label">ZELQORA</h2>
          {isDrawer && (
            <button type="button" className="header-icon-btn sidebar-close-btn" onClick={onClose} aria-label="Close navigation">
              <X size={16} />
            </button>
          )}
        </div>

        <nav className="sidebar-menu" ref={navRef}>
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = activeTab === item.id;
            return (
              <div
                key={item.id}
                role="button"
                tabIndex={isDrawer && !open ? -1 : 0}
                aria-current={isActive ? 'page' : undefined}
                aria-label={isRail ? item.title : undefined}
                title={isRail ? item.title : undefined}
                className={`sidebar-item ${isActive ? 'active' : ''}`}
                onClick={() => navigate(item.id)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    navigate(item.id);
                  }
                }}
              >
                <Icon size={18} color={isActive ? 'var(--color-violet-500)' : 'var(--text-muted)'} aria-hidden="true" />
                <span className="sidebar-label">{item.label}</span>
              </div>
            );
          })}
        </nav>
      </div>

      <div className="sidebar-bottom">
        {onToggleCollapsed && (
          <button
            type="button"
            className="sidebar-collapse-btn"
            onClick={onToggleCollapsed}
            aria-label={isRail ? 'Expand sidebar' : 'Collapse sidebar'}
            title={isRail ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {isRail ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
            <span className="sidebar-label">Collapse</span>
          </button>
        )}

        {/* System status: in the rail only the icon shows; the text stays for screen readers and the tooltip. */}
        <div className="sidebar-footer" title={isRail ? statusText : undefined}>
          <div className="sidebar-footer-heading sidebar-label">SYSTEM STATUS</div>
          <div className="sidebar-waveform sidebar-label" aria-hidden="true">
            {[40, 80, 100, 60, 90, 50].map((h, i) => (
              <span key={i} className={`sidebar-wave-bar wave-h${h}`} />
            ))}
          </div>
          <div role="status" className={`sidebar-status ${statusTone}`}>
            <StatusIcon size={14} aria-hidden="true" />
            <span className="sidebar-label">{statusText}</span>
          </div>
          <div className="sidebar-version sidebar-label">ZELQORA {version ? `v${version}` : ''}</div>
        </div>
      </div>
    </aside>
  );
}
