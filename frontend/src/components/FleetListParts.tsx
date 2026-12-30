import type { ReactNode } from 'react';
import { useClusterLoad } from '../hooks/useClusterLoad';
import type { FleetListState } from '../hooks/useFleetList';
import Placeholder from './Placeholder';

export type ShownList<T> = Pick<FleetListState<T>, 'items' | 'total' | 'page' | 'setPage' | 'pageSize' | 'error' | 'reload'>;
type ListProps = { list: ShownList<unknown>; name: string };
type NoticeProps = { list: Pick<ShownList<unknown>, 'items' | 'error' | 'reload'>; name: string; shape?: ReactNode };

/** Says that a fleet list couldn't be loaded, or that it is loading; nothing once it shows. `shape`: how it will look (Placeholder.tsx). */
export function FleetListNotice({ list, name, shape }: NoticeProps) {
  if (list.error) {
    return (
      <div className="zq-approvals-error" role="alert">
        <span>Couldn’t load the {name}: {list.error}{list.items && ' What is shown may be out of date.'}</span>
        <button type="button" className="btn btn-secondary" onClick={list.reload}>Try again</button>
      </div>
    );
  }
  return list.items ? null : <Placeholder text={`Loading the ${name}…`}>{shape}</Placeholder>;
}

/** For what needs the clusters while they aren't known: they are loading, or couldn't be loaded. */
export function ClustersNotice({ shape }: { shape?: ReactNode }) {
  const { loadError, onRetry } = useClusterLoad();
  return <FleetListNotice list={{ items: null, error: loadError, reload: onRetry }} name="clusters" shape={shape} />;
}

/** Which entries are shown, and the buttons to the other pages; nothing when they fit on one. */
export function FleetListPager({ list, name }: ListProps) {
  const { items, total, page, setPage, pageSize } = list;
  if (!items || total <= pageSize) return null;
  const first = page * pageSize + 1;
  return (
    <nav className="zq-inc-pager" aria-label={`Pages of ${name}`}>
      <span role="status">{first} to {first + items.length - 1} of {total}</span>
      <button type="button" className="btn btn-secondary" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
      <button type="button" className="btn btn-secondary" disabled={first + pageSize > total} onClick={() => setPage(page + 1)}>Next</button>
    </nav>
  );
}
