import { useMemo, useState } from 'react';
import type { Sort } from '../components/FleetTable';
import { sortRows } from '../utils/sortRows';
import type { SortValue } from '../utils/sortRows';
import { useLocalPage } from './useFleetList';

/** Sorting and pages for a table whose rows the browser has all of (null: not loaded yet). `sorters` has a value per column. */
export function useLocalTable<T>(rows: T[] | null, sorters: Record<string, (row: T) => SortValue>, start: Sort, pageSize = 50) {
  const [sort, onSort] = useState(start);
  const sorted = useMemo(() => rows && sortRows(rows, sorters[sort.key], sort.desc), [rows, sorters, sort]);
  return { sort, onSort, page: useLocalPage(sorted, `${sort.key} ${sort.desc}`, pageSize) };
}
