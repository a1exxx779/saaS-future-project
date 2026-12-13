import { useCallback, useEffect, useState } from 'react';
import { useViewport } from './useViewport';
import type { Viewport } from './useViewport';

const NAV_COLLAPSED_KEY = 'zelqora_nav_collapsed';

export type NavMode = 'drawer' | 'rail' | 'full';

export interface NavLayout {
  viewport: Viewport;
  /** A drawer on phones, an icon rail on tablets (or when collapsed), the full sidebar on desktop. */
  mode: NavMode;
  /** Whether the phone drawer is open. */
  open: boolean;
  openNav: () => void;
  closeNav: () => void;
  /** Collapses the desktop sidebar to the rail, or expands it; remembered in this browser. Desktop only. */
  toggleCollapsed?: () => void;
}

/** The navigation's layout. The drawer closes when the page or the viewport changes. */
export function useNavLayout(activePage: string): NavLayout {
  const viewport = useViewport();
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(NAV_COLLAPSED_KEY) === 'true');
  const [open, setOpen] = useState(false);

  const openNav = useCallback(() => setOpen(true), []);
  const closeNav = useCallback(() => setOpen(false), []);
  const toggleCollapsed = useCallback(() => {
    setCollapsed((was) => {
      localStorage.setItem(NAV_COLLAPSED_KEY, String(!was));
      return !was;
    });
  }, []);

  useEffect(() => {
    setOpen(false);
  }, [activePage, viewport]);

  const mode: NavMode = viewport === 'phone' ? 'drawer' : viewport === 'tablet' || collapsed ? 'rail' : 'full';
  return { viewport, mode, open, openNav, closeNav, toggleCollapsed: viewport === 'desktop' ? toggleCollapsed : undefined };
}
