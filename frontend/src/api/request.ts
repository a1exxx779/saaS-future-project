import { formatApiError } from '../components/MfaEnrollment';
import { apiFetch } from './client';

/** Sends a change and gets the answer. Throws an Error with the server's reason, or with `fallback` when it gave none. */
export async function request<T>(url: string, fallback: string, method: 'POST' | 'PUT' | 'PATCH' | 'DELETE', body?: object): Promise<T> {
  let res: Response;
  try {
    res = await apiFetch(url, { method, ...(body && { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }) });
  } catch {
    throw new Error(fallback);
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(formatApiError(data?.detail) || fallback);
  return data as T;
}
