import { useCallback, useEffect, useState } from 'react';
import { getJson } from '../api/fleetLists';
import { messageOf } from '../utils/incidents';

export interface Answer<T> {
  /** null until the first answer. What came last stays when loading it again fails. */
  data: T | null;
  setData: (data: T | null) => void;
  /** Why it couldn't be loaded; empty when it could. */
  error: string;
  reload: () => Promise<void>;
}

/** What the server answers at `url`. Nothing is asked without one. */
export function useAnswer<T>(url: string | null): Answer<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const reload = useCallback(async () => {
    if (!url) return;
    try {
      setData(await getJson<T>(url));
      setError('');
    } catch (err) {
      setError(messageOf(err));
    }
  }, [url]);
  useEffect(() => { reload(); }, [reload]);
  return { data, setData, error, reload };
}
