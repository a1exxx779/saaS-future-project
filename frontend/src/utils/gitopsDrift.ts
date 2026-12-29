import { count } from './words';

/** What GET /api/v1/gitops/drift answers, and how the GitOps page puts it into words. */
export interface GitDrift {
  git_status?: 'NOT_CONNECTED' | 'NOT_READ' | 'READ';
  git_manifest_source?: string | null;
  /** Why no manifest could be read. */
  git_problem?: string | null;
  /** The first parts of the repository that couldn't be read, and how many there are. */
  git_unread?: string[];
  git_unread_count?: number;
  repository_id?: string | null;
  git_repo_url?: string;
  target_branch?: string;
  available_branches?: string[];
  manifest_path?: string;
  declared_workloads_count?: number;
  total_workloads_audited?: number;
  drifted_workloads_count?: number;
  drifts?: DriftItem[];
}

export interface DriftItem {
  cluster_id: string;
  cluster_name: string;
  namespace: string;
  resource_name: string;
  resource_type: string;
  drift_type: string;
  /** An image, or a number of copies. */
  git_value: string;
  live_value: string;
  gitops_sync_command: string;
  /** The connected repository that declares it, and its name where there are several. */
  repository_id?: string;
  repository?: string;
}

export interface ArgoApplication {
  name: string;
  sync_status: string;
  health_status: string;
  target_revision?: string;
}

export interface FluxResource {
  kind: string;
  name: string;
  ready: boolean;
  revision?: string;
}

/** What GET /api/v1/gitops/controllers/live answers about one of the two. `connected`: it answered now. */
interface Controller {
  enabled?: boolean;
  connected?: boolean;
  error?: string | null;
}

export interface Controllers {
  argocd_live?: Controller & { applications?: ArgoApplication[]; out_of_sync_count?: number };
  flux_live?: Controller & { resources?: FluxResource[]; failed_count?: number };
}

/** "Not connected" only when it was never set up: one that doesn't answer, or couldn't be asked, isn't. */
export function controllerState(live: Controllers | null, controller: Controller | undefined, found: string): string {
  if (!live) return "Couldn't be loaded";
  if (controller?.connected) return found;
  return controller?.enabled ? "Doesn't answer" : 'Not connected';
}

/** `value` in two: what it begins with like `other`, up to a whole part of an image's name, and the rest. */
export function differingPart(value: string, other: string): [string, string] {
  let same = 0;
  while (same < value.length && value[same] === other[same]) same += 1;
  const cut = Math.max(...['/', ':', '@'].map((c) => value.slice(0, same).lastIndexOf(c))) + 1;
  return [value.slice(0, cut), value.slice(cut)];
}

const SOURCES: Record<string, string> = {
  KUSTOMIZE_RENDERED: 'Kustomize',
  HELM_RENDERED: 'Helm chart',
  LIVE_GIT_FETCH: 'YAML files',
};

export function driftLabel(driftType = ''): string {
  if (driftType.startsWith('GIT_IMAGE_MISMATCH')) return 'Different image';
  if (driftType.startsWith('GIT_REPLICA_DRIFT')) return 'Different number of copies';
  return 'Different';
}

/** Identifies one difference: a workload can differ in its image and in its number of copies, and from more than one repository. */
export function driftId(drift: DriftItem): string {
  return [drift.repository_id, drift.cluster_name, drift.namespace, drift.resource_type, drift.resource_name, drift.drift_type].join('/');
}

/** Where the manifests came from, or why there are none. `null`: the comparison couldn't be loaded. */
export function manifestSource(drift: GitDrift | null): string {
  if (!drift) return 'Unknown';
  if (drift.git_status === 'NOT_CONNECTED') return 'Not connected';
  if (drift.git_status !== 'READ') return "Couldn't be read";
  return SOURCES[drift.git_manifest_source || ''] || 'Git';
}

export interface DriftSummary {
  /** `ok` only when workloads were compared and none differs. */
  tone: 'ok' | 'different' | 'unknown';
  title: string;
  detail: string;
}

/** For a repository whose last cluster was deleted. */
export const NO_CLUSTERS: DriftSummary = {
  tone: 'unknown', title: 'No cluster to compare with', detail: 'The clusters that this repository was for are no longer in ZELQORA. An admin can choose others in its settings.',
};

/** What the comparison found. It never says "in sync" unless something was read from Git and compared. `chosen`: the
    repository is only for the clusters that an admin chose. */
export function driftSummary(drift: GitDrift | null, chosen = false): DriftSummary {
  if (!drift) {
    return { tone: 'unknown', title: "The comparison couldn't be loaded", detail: 'Try again in a moment.' };
  }
  const branch = drift.target_branch || 'main';
  if (drift.git_status === 'NOT_CONNECTED') {
    return {
      tone: 'unknown',
      title: 'No Git repository is connected',
      detail:
        'Connect the repository that holds your Kubernetes manifests to see where your running workloads differ from it. An organization admin can connect one.',
    };
  }
  if (drift.git_status !== 'READ') {
    return {
      tone: 'unknown',
      title: 'No manifests could be read',
      detail: `${drift.git_problem || 'Check the folder, the branch and the access token.'} Nothing was compared.`,
    };
  }
  const compared = drift.total_workloads_audited || 0;
  const declared = count(drift.declared_workloads_count || 0, 'workload', 'workloads');
  if (!compared) {
    return {
      tone: 'unknown',
      title: 'Nothing to compare',
      detail: `Git declares ${declared} on branch "${branch}", but none runs in ${chosen ? 'the clusters it is compared with' : 'your clusters'} under the same name and namespace.`,
    };
  }
  const drifted = drift.drifted_workloads_count || 0;
  const comparedText = `${count(compared, 'running workload was', 'running workloads were')} compared with branch "${branch}".`;
  if (drifted) {
    return { tone: 'different', title: `${count(drifted, 'workload differs', 'workloads differ')} from Git`, detail: comparedText };
  }
  return drift.git_unread_count
    ? { tone: 'unknown', title: 'No differences in what could be read', detail: `${comparedText} The rest of the repository may differ.` }
    : { tone: 'ok', title: 'No differences found', detail: `${comparedText} Images and numbers of copies match.` };
}
