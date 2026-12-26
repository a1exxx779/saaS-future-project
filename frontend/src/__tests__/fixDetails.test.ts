import { describe, expect, it } from 'vitest';
import { fixDetails } from '../utils/remediationStatus';

describe('the result of a fix, as people read it', () => {
  it('leaves out the statuses the server puts before the agent’s own words', () => {
    expect(fixDetails('[Before -> After: OOMKilled -> COMPLETED] Raised the limit to 288Mi.')).toBe('Raised the limit to 288Mi.');
    expect(fixDetails('[Before -> After: CrashLoopBackOff -> FAILED]')).toBe('');
  });
  it('keeps every other text as it is', () => {
    expect(fixDetails('Expired, not run: [Before -> After: a] stays.')).toBe('Expired, not run: [Before -> After: a] stays.');
    expect(fixDetails(null)).toBe('');
    expect(fixDetails(undefined)).toBe('');
  });
});
