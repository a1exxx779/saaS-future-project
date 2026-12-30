import { useEffect, useRef } from 'react';
import { hasOpenModal } from '../components/Modal';
import { NAV_ITEMS } from '../navigation';
import type { TabId } from '../types/api';
import { moveToRow, singleKeysOn, takesKeys } from '../utils/singleKeys';
import type { DialogName, Dialogs } from './useDialogs';

/** How long G waits for the page's letter. */
const GO_MS = 1500;

export interface ShortcutsOptions {
  /** False on the sign-in screen: nothing listens. */
  active: boolean;
  admin: boolean;
  dialogs: Dialogs;
  goTo: (page: TabId) => void;
}

/**
 * The app's keys. Ctrl/⌘+K opens or closes the command palette, Ctrl/⌘+B an admin's terminal. Without Ctrl: ? shows
 * all keys, J and K move through a list, G and a letter go to a page (navigation.ts). None acts over another open
 * dialog, whose focus trap keeps the keys, and the ones without Ctrl never while somebody types.
 */
export function useShortcuts({ active, admin, dialogs, goTo }: ShortcutsOptions): void {
  const latest = useRef({ admin, dialogs, goTo });
  useEffect(() => { latest.current = { admin, dialogs, goTo }; });

  useEffect(() => {
    if (!active) return undefined;
    let goUntil = 0;

    const toggle = (name: DialogName, e: KeyboardEvent) => {
      const { isOpen, open, close } = latest.current.dialogs;
      const shown = isOpen(name);
      if (!shown && hasOpenModal()) return;
      e.preventDefault();
      if (shown) close(name);
      else open(name);
    };

    const handleKeyDown = (e: KeyboardEvent) => {
      const key = e.key.toLowerCase();
      if (e.altKey || e.isComposing || e.defaultPrevented) return;
      if (e.metaKey || e.ctrlKey) {
        if (e.shiftKey) return;
        if (key === 'k') toggle('palette', e);
        else if (key === 'b' && latest.current.admin) toggle('terminal', e);
        return;
      }

      if (key === 'shift' || takesKeys(e.target) || !singleKeysOn()) return;
      if (key === '?') {
        if (!e.repeat) toggle('shortcuts', e);
        return;
      }
      if (hasOpenModal() || e.shiftKey) return;
      const going = Date.now() < goUntil;
      goUntil = 0;
      const page = going && NAV_ITEMS.find((item) => item.goKey === key);
      if (page) {
        e.preventDefault();
        latest.current.goTo(page.id);
      } else if (key === 'g' && !e.repeat) {
        goUntil = Date.now() + GO_MS;
      } else if ((key === 'j' || key === 'k') && moveToRow(key === 'j' ? 1 : -1)) {
        e.preventDefault();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [active]);
}
