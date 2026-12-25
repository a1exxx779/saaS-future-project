import { useEffect, useState } from 'react';

/** The time, kept up to date for texts such as "5 min ago". */
export function useNow(everyMs = 15_000): number {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), everyMs);
    return () => clearInterval(timer);
  }, [everyMs]);
  // The clock runs only every few seconds; a render in between shouldn't put a new report in the future.
  return Math.max(now, Date.now() - everyMs);
}
