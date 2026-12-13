import { useCallback, useEffect, useRef, useState } from 'react';

export type ToastType = 'info' | 'success' | 'warning' | 'error';

export interface Toast {
  msg: string;
  type: ToastType;
}

/** Shows a message to the user; every part of the app gets this function to report what happened. */
export type TriggerToast = (msg: string, type?: ToastType) => void;

/**
 * The app's toast: one message at a time, shown for `durationMs`. A new message replaces the current one and gets
 * the full time (the old one's timer no longer cuts it short). `triggerToast` keeps its identity across renders.
 */
export function useToast(durationMs = 4000): { toast: Toast | null; triggerToast: TriggerToast } {
  const [toast, setToast] = useState<Toast | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const triggerToast = useCallback<TriggerToast>(
    (msg, type = 'info') => {
      if (timer.current) clearTimeout(timer.current);
      setToast({ msg, type });
      timer.current = setTimeout(() => {
        timer.current = null;
        setToast(null);
      }, durationMs);
    },
    [durationMs]
  );

  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
    },
    []
  );

  return { toast, triggerToast };
}
