/** The issues that aren't a pod's, by their status. `pod_name` is then the name of this. */
const OTHER_KINDS: Record<string, { label: string; resource: string }> = {
  JobFailed: { label: 'Job', resource: 'job' },
  CronJobFailed: { label: 'Scheduled job', resource: 'cronjob' },
  VolumeAlmostFull: { label: 'Volume', resource: 'pvc' },
  ServiceWithoutPods: { label: 'Service', resource: 'service' },
};

/** What an issue is about when it isn't a pod: "Job", "Scheduled job", "Volume", "Service". Empty for a pod. */
export const otherKind = (status?: string | null): string => OTHER_KINDS[status || '']?.label || '';

/** The command that shows what Kubernetes knows about the pod, job, volume or Service. */
export const describeCommand = (issue: { pod_name: string; namespace?: string | null; status?: string | null }): string =>
  `kubectl describe ${OTHER_KINDS[issue.status || '']?.resource || 'pod'} ${issue.pod_name} -n ${issue.namespace || 'default'}`;
