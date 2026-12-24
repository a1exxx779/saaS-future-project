import { useCallback, useMemo, useReducer } from 'react';

/** The app's dialogs, other than a cluster's own detail (that one follows the selected cluster). */
export type DialogName =
  | 'addCluster'
  | 'costRadar'
  | 'scorecard'
  | 'security'
  | 'terminal'
  | 'docs'
  | 'presentation'
  | 'gitops'
  | 'gitopsRepository'
  | 'report'
  | 'auth'
  | 'tour';

/** What the product tour can open. Closing one of them goes back to the tour. */
export type TourDialog = 'docs' | 'presentation';

export interface DialogState {
  open: ReadonlySet<DialogName>;
  /** The dialog the tour opened, if it is still open: closing it reopens the tour. */
  returnToTour: TourDialog | null;
}

export type DialogAction =
  | { type: 'open'; name: DialogName }
  | { type: 'close'; name: DialogName }
  | { type: 'openFromTour'; name: TourDialog };

const withOpen = (open: ReadonlySet<DialogName>, name: DialogName, isOpen: boolean): ReadonlySet<DialogName> => {
  if (open.has(name) === isOpen) return open;
  const next = new Set(open);
  if (isOpen) next.add(name);
  else next.delete(name);
  return next;
};

export function dialogReducer(state: DialogState, action: DialogAction): DialogState {
  switch (action.type) {
    case 'open':
      return state.open.has(action.name) ? state : { ...state, open: withOpen(state.open, action.name, true) };
    case 'close': {
      if (!state.open.has(action.name)) return state;
      const open = withOpen(state.open, action.name, false);
      if (state.returnToTour === action.name) {
        return { open: withOpen(open, 'tour', true), returnToTour: null };
      }
      return { ...state, open };
    }
    case 'openFromTour':
      return { open: withOpen(withOpen(state.open, 'tour', false), action.name, true), returnToTour: action.name };
    default:
      return state;
  }
}

export interface Dialogs {
  isOpen: (name: DialogName) => boolean;
  open: (name: DialogName) => void;
  close: (name: DialogName) => void;
  /** Opens a dialog from the product tour, which comes back when that dialog closes. */
  openFromTour: (name: TourDialog) => void;
}

/**
 * Which dialogs are open. The product tour starts open on a first visit (until the user hides it), and a dialog
 * opened from the tour returns to it when closed.
 */
export function useDialogs(): Dialogs {
  const [state, dispatch] = useReducer(dialogReducer, undefined, (): DialogState => ({
    open: new Set<DialogName>(localStorage.getItem('zelqora_hide_splash') === 'true' ? [] : ['tour']),
    returnToTour: null,
  }));

  const open = useCallback((name: DialogName) => dispatch({ type: 'open', name }), []);
  const close = useCallback((name: DialogName) => dispatch({ type: 'close', name }), []);
  const openFromTour = useCallback((name: TourDialog) => dispatch({ type: 'openFromTour', name }), []);

  return useMemo(
    () => ({ isOpen: (name: DialogName) => state.open.has(name), open, close, openFromTour }),
    [state.open, open, close, openFromTour]
  );
}
