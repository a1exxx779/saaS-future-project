import { useCallback, useMemo, useReducer } from 'react';

/** The app's dialogs, other than a cluster's own detail (that one follows the selected cluster). */
export type DialogName =
  | 'addCluster'
  | 'security'
  | 'terminal'
  | 'docs'
  | 'auth'
  | 'palette'
  | 'shortcuts'
  | 'tour';

export type OpenDialogs = ReadonlySet<DialogName>;

export type DialogAction = { type: 'open' | 'close'; name: DialogName };

export function dialogReducer(open: OpenDialogs, { type, name }: DialogAction): OpenDialogs {
  if (open.has(name) === (type === 'open')) return open;
  const next = new Set(open);
  if (type === 'open') next.add(name);
  else next.delete(name);
  return next;
}

export interface Dialogs {
  isOpen: (name: DialogName) => boolean;
  open: (name: DialogName) => void;
  close: (name: DialogName) => void;
}

/** Which dialogs are open. The product tour starts open until the user has seen it once in this browser. */
export function useDialogs(): Dialogs {
  const [state, dispatch] = useReducer(dialogReducer, undefined, (): OpenDialogs =>
    new Set<DialogName>(localStorage.getItem('zelqora_hide_splash') === 'true' ? [] : ['tour']));

  const open = useCallback((name: DialogName) => dispatch({ type: 'open', name }), []);
  const close = useCallback((name: DialogName) => dispatch({ type: 'close', name }), []);

  return useMemo(
    () => ({ isOpen: (name: DialogName) => state.has(name), open, close }),
    [state, open, close]
  );
}
