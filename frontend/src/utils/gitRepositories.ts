/** A connected Git repository, as GET /api/v1/gitops/repositories lists it. */
export interface GitRepository {
  id: string;
  repo_url: string;
  target_branch: string;
  available_branches: string[];
  /** Empty: the top folder. */
  manifest_path: string;
  auth_token_configured: boolean;
  /** Whether operators may send fixes there as pull requests. */
  pull_requests: boolean;
  /** False: only the clusters in `cluster_ids`, which is empty once the last of them was deleted. */
  all_clusters: boolean;
  cluster_ids: string[];
}

export const REPOSITORIES = '/api/v1/gitops/repositories';
export const repositoryUrl = (id: string) => `${REPOSITORIES}/${encodeURIComponent(id)}`;

/** A repository without its host: "acme/fleet" for https://github.com/acme/fleet.git. */
export function repositoryName(url: string): string {
  const path = url.replace(/^[a-z][a-z0-9+.-]*:\/\//i, '').split('/').slice(1).filter((part) => part && part !== '_git').join('/');
  return path.replace(/\.git$/, '') || url;
}

export const folderName = (folder: string) => folder || 'top folder';

const inFolder = (folder: string) => (folder ? `folder ${folder}` : 'top folder');

/** One place in Git in a line of text: "acme/fleet, folder k8s". */
export const placeName = (url: string, folder: string) => `${repositoryName(url)}, ${inFolder(folder)}`;

/** A name for each connected repository. One can be connected more than once, and two hosts can have the same: those get their whole address and branch. */
export function placeNames(repositories: GitRepository[]): Record<string, string> {
  const short = repositories.map((r) => placeName(r.repo_url, r.manifest_path));
  return Object.fromEntries(repositories.map((r, i) => [
    r.id,
    short.indexOf(short[i]) === short.lastIndexOf(short[i]) ? short[i] : `${r.repo_url.replace(/^[a-z]+:\/\//i, '')}, ${inFolder(r.manifest_path)}, branch ${r.target_branch}`,
  ]));
}

/** Whether there is a cluster to compare it with. */
export const hasClusters = (repository: GitRepository) => repository.all_clusters || repository.cluster_ids.length > 0;
