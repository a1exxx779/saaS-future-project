// Simple item 3: what a row of the incident list says about the fix, and the words an error is found by.
import { describe, expect, it } from 'vitest';
import type { ListedIncident } from '../types/api';
import { listedFix } from '../utils/listedFix';
import { problemWords, statusesFor } from '../utils/problemWords';

type Row = Pick<ListedIncident, 'latest_fix' | 'planned_fix' | 'status'>;
const say = (row: Partial<Row>) => listedFix({ status: 'ACTIVE', latest_fix: null, planned_fix: null, ...row } as ListedIncident);
const ran = (status: string, over = {}) => ({ action_type: 'scale_memory', runbook_name: null, status, ...over });
const plan = (over = {}) => ({ action_type: 'rollback', measuring: false, out_of_date: false, ...over });

describe('the fix of an incident in the list', () => {
  it.each<[string, Partial<Row>, ReturnType<typeof listedFix>]>([
    ['waits for approval', { latest_fix: ran('PENDING_APPROVAL') }, { name: 'Raise the memory limit', state: 'Waiting for approval' }],
    ['is suggested', { planned_fix: plan() }, { name: 'Roll back to an earlier version', state: 'Suggested' }],
    ['is suggested after one that was rejected', { latest_fix: ran('REJECTED'), planned_fix: plan() },
      { name: 'Roll back to an earlier version', state: 'Suggested', before: 'Before: Raise the memory limit, rejected' }],
    ['failed, and nothing else is known', { latest_fix: ran('FAILED') }, { name: 'Raise the memory limit', state: 'Fix failed' }],
    ['is a runbook', { latest_fix: ran('FAILED', { runbook_name: 'Clear the cache' }) }, { name: 'Runbook: Clear the cache', state: 'Fix failed' }],
    ['is for a person', { planned_fix: plan({ action_type: null }) }, { name: 'Fix it by hand', state: 'No safe automatic fix' }],
    ['is for a person, as an old report says', { planned_fix: plan({ action_type: null, out_of_date: true }) },
      { name: 'Fix it by hand', state: 'No safe automatic fix, from an old report' }],
    ['is still being measured', { planned_fix: plan({ action_type: null, measuring: true }) }, { name: 'Still measuring', state: 'No fix yet' }],
    ['is unknown', {}, { name: 'No fix known', state: '', none: true }],
    ['was never needed', { status: 'RESOLVED' }, { name: 'No fix was run', state: '', none: true }],
    ['solved it', { status: 'RESOLVED', latest_fix: ran('COMPLETED') }, { name: 'Raise the memory limit', state: 'Fixed and verified' }],
  ])('%s', (_, row, words) => expect(say(row)).toEqual(words));
});

describe('searching in plain words', () => {
  it('knows which errors the words stand for', () => {
    expect(statusesFor(' Out of Memory ')).toEqual(['OOMKilled']);
    expect(statusesFor("can't download")).toEqual(expect.arrayContaining(['ImagePullBackOff', 'ErrImagePull'])); // as a keyboard types it
    for (const status of statusesFor('crash')) expect(problemWords(status).title.toLowerCase()).toContain('crash');
  });

  it('leaves names, and words too short to mean one, to the server', () => {
    for (const text of ['', '  ', 'of', 'cart-0']) expect(statusesFor(text)).toEqual([]);
  });
});
