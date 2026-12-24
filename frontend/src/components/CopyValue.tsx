import { useState } from 'react';
import { Check, Copy } from 'lucide-react';

/** A labelled value to paste into another system, with a Copy button. */
export default function CopyValue({ label, value }: { label: string; value: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };
  return (
    <div className="zq-saml-sp-row">
      <div>
        <div className="zq-saml-sp-label">{label}</div>
        <code className="zq-saml-sp-value">{value}</code>
      </div>
      <button type="button" className="btn btn-secondary zq-saml-copy" onClick={copy} aria-label={`Copy ${label}`}>
        {copied ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />} {copied ? 'Copied' : 'Copy'}
      </button>
    </div>
  );
}
