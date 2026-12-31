import { useState } from 'react';
import { RefreshCw } from 'lucide-react';

/** Asks the server again for what a page shows. Not for what is typed in a form: that would be lost. */
export default function RefreshButton({ answers }: { answers: { reload: () => Promise<void> }[] }) {
  const [busy, setBusy] = useState(false);
  const refresh = async () => {
    setBusy(true);
    await Promise.all(answers.map((answer) => answer.reload()));
    setBusy(false);
  };
  return <button type="button" className="btn btn-secondary" onClick={refresh} disabled={busy}><RefreshCw size={14} aria-hidden="true" /> Refresh</button>;
}
