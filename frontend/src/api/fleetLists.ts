import { apiFetch } from './client';
import { formatApiError } from '../components/MfaEnrollment';
import type { FleetFailingPod, FleetNamespace, FleetNode, FleetPage } from '../types/api';

/** What each fleet list holds. The cluster list has none of it: these load only where they are shown. */
export interface FleetLists {
  'failing-pods': FleetFailingPod;
  nodes: FleetNode;
  namespaces: FleetNamespace;
}

export type FleetQuery = Record<string, string | number | string[] | undefined>;

/** Gets a JSON answer, or throws an Error whose message can be shown. */
export async function getJson<T>(url: string): Promise<T> {
  let res: Response;
  try {
    res = await apiFetch(url);
  } catch {
    throw new Error("the server can't be reached.");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok || data === null) throw new Error(formatApiError(data?.detail) || `the server answered ${res.status}.`);
  return data as T;
}

/** One page of a fleet list. */
export async function fetchFleetList<K extends keyof FleetLists>(list: K, query: FleetQuery = {}): Promise<FleetPage<FleetLists[K]>> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (Array.isArray(value)) value.forEach((one) => params.append(key, one));
    else if (value !== undefined && value !== '') params.set(key, String(value));
  }
  const page = await getJson<FleetPage<FleetLists[K]>>(`/api/v1/fleet/${list}?${params}`);
  if (!Array.isArray(page.items)) throw new Error("the server's answer couldn't be read.");
  return page;
}
