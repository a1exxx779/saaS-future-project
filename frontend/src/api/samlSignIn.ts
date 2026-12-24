/**
 * The browser's half of a SAML sign-in. Before leaving for the identity provider the app keeps a random secret in
 * this tab and sends only its SHA-256 to the server; the one-time code the server returns afterwards is exchanged
 * together with the secret, so an answer from the identity provider can't sign in a browser that didn't start it.
 */
export const SAML_VERIFIER_KEY = 'zelqora_saml_verifier';
export const SAML_CALLBACK_PATH = '/auth/saml/callback';

function base64Url(bytes: Uint8Array): string {
  let binary = '';
  bytes.forEach((b) => {
    binary += String.fromCharCode(b);
  });
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

/** A new secret (kept in sessionStorage) and the challenge to send to /auth/saml/start. */
export async function newSamlChallenge(): Promise<string> {
  const verifier = base64Url(crypto.getRandomValues(new Uint8Array(32)));
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
  sessionStorage.setItem(SAML_VERIFIER_KEY, verifier);
  return base64Url(new Uint8Array(digest));
}

/** The secret of the sign-in in progress, removed so it is used once. */
export function takeSamlVerifier(): string | null {
  const verifier = sessionStorage.getItem(SAML_VERIFIER_KEY);
  sessionStorage.removeItem(SAML_VERIFIER_KEY);
  return verifier;
}
