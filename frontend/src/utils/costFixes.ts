import { describeRemediationStatus } from './remediationStatus';

// A lower request that was proposed to save costs fixes no error, so its result has words of its own.
const RESULTS: Record<string, string> = {
  COMPLETED: 'Lowered, app is ready',
  REGRESSED: 'Lowered, but the app has a problem since',
  UNVERIFIED: 'Lowered, but not confirmed',
  FAILED: 'Not lowered',
  EXPIRED: 'Expired, not lowered',
};

export const costFixResult = (status: string): string => RESULTS[status] || describeRemediationStatus(status).label;
