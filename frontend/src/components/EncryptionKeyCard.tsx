import type { Answer } from '../hooks/useAnswer';
import { count } from '../utils/words';
import PagePanel, { LoadProblem } from './PagePanel';

export const ENCRYPTION_KEY = '/api/v1/operator/encryption-key';

/** GET /api/v1/operator/encryption-key */
export interface EncryptionKeyStatus {
  /** ZELQORA_ENC_KEY_PREVIOUS is set. */
  replacing: boolean;
  stored: number;
  /** Stored secrets only the previous key reads. */
  waiting: number;
  /** Stored secrets that no key of this server reads. */
  unreadable: { what: string; count: number }[];
}

const secrets = (n: number) => count(n, 'stored secret', 'stored secrets');

/**
 * How the replacement of the server's encryption key goes. Only for the people who run this server (OPERATOR_EMAILS), and
 * only while there is something to do.
 */
export default function EncryptionKeyCard({ status }: { status: Answer<EncryptionKeyStatus> }) {
  if (status.error && !status.data) {
    return <PagePanel title="Encryption key"><LoadProblem what="the state of the encryption key" error={status.error} onRetry={status.reload} /></PagePanel>;
  }
  const key = status.data;
  const lost = (key?.unreadable || []).reduce((sum, u) => sum + u.count, 0);
  if (!key || (!key.replacing && !lost)) return null;
  return (
    <PagePanel title="Encryption key" note="It protects the keys, addresses and two-step sign-in secrets ZELQORA stores. You see this because you run this server.">
      {key.replacing && key.waiting > 0 && (
        <p>
          <strong>The key is being replaced.</strong> {key.waiting} of {secrets(key.stored)} still {key.waiting === 1 ? 'needs' : 'need'} the previous key.
          ZELQORA encrypts them with the new key by itself, from about five minutes after the server starts. Keep <code>ZELQORA_ENC_KEY_PREVIOUS</code> until this page says it can go.
        </p>
      )}
      {key.replacing && key.waiting === 0 && (
        <p><strong>The key is replaced.</strong> No stored secret needs the previous key any more. You can remove <code>ZELQORA_ENC_KEY_PREVIOUS</code> from the server’s settings.</p>
      )}
      {lost > 0 && (
        <>
          <p className="zq-form-error" role="alert">{secrets(lost)} can’t be read with this server’s key: {key.unreadable.map((u) => `${u.what} (${u.count})`).join(', ')}.</p>
          <p>If you still have the key they were saved with, set it as <code>ZELQORA_ENC_KEY_PREVIOUS</code>: ZELQORA then reads them again. Without it, they have to be entered again.</p>
        </>
      )}
    </PagePanel>
  );
}
