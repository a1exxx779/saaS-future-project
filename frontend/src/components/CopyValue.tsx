import { useState } from 'react';
import { Check, Copy } from 'lucide-react';

/** Copies `value`. `label` says what it is to a screen reader; `text` is on the button until it is pressed. */
export function CopyButton({ label, value, text = 'Copy', className }: { label: string; value: string; text?: string; className: string }) {
  const [result, setResult] = useState('');
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setResult('Copied');
    } catch {
      setResult('Couldn’t copy'); // refused by the browser
    }
    setTimeout(() => setResult(''), 1500);
  };
  return (
    <button type="button" className={`btn btn-secondary ${className}`} onClick={copy} aria-label={`${text === 'Copy' ? 'Copy' : `${text}: copy`} ${label}`} title={value}>
      {result === 'Copied' ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />} {result || text}
    </button>
  );
}

/** A labelled value to paste into another system, with a Copy button. */
export default function CopyValue({ label, value }: { label: string; value: string }) {
  return (
    <div className="zq-saml-sp-row">
      <div>
        <div className="zq-saml-sp-label">{label}</div>
        <code className="zq-saml-sp-value">{value}</code>
      </div>
      <CopyButton label={label} value={value} className="zq-saml-copy" />
    </div>
  );
}
