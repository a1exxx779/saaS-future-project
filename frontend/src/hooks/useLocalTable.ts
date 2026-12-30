import { useMemo } from 'react';
import { sortRows } from '../utils/sortRows';
import type { SortValue } from '../utils/sortRows';
import { useLocalPage } from './useFleetList';
import { useSort } from './useView';
import type { Sort } from './useView';

/**
 * Sorting and pages for a table whose rows the browser has all of (null: not loaded yet). `sorters` has a value per
 * column. `params`: where the address says the column and the page; without them they stay out of it.
 */
export function useLocalTable<T>(
  rows: T[] | null, sorters: Record<string, (row: T) => SortValue>, start: Sort, pageSize = 50, params?: { sort: string; page: string },
) {
  const [sort, onSort] = useSort(Object.keys(sorters), start, params?.sort || '', params?.page);
  const sorted = useMemo(() => rows && sortRows(rows, sorters[sort.key], sort.desc), [rows, sorters, sort]);
  return { sort, onSort, page: useLocalPage(sorted, `${sort.key} ${sort.desc}`, pageSize, params?.page) };
}
