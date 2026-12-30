import { createContext, useContext } from 'react';

/** Whether the list of clusters is known. An empty one means that none is connected only once it was loaded. */
export interface ClusterLoad {
  /** It was loaded at least once. */
  loaded: boolean;
  /** Why the last try to load it failed; empty when it didn't. */
  loadError: string;
  onRetry: () => void;
}

/** Given by the app. A part shown without it is handed clusters that are known. */
export const ClusterLoadContext = createContext<ClusterLoad>({ loaded: true, loadError: '', onRetry: () => {} });

export const useClusterLoad = (): ClusterLoad => useContext(ClusterLoadContext);
