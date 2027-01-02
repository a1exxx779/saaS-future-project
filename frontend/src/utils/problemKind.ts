/** The issues that aren't a pod's, by their status. `pod_name` is then the name of this. */
const OTHER_KINDS: Record<string, { label: string; resource: string }> = {
  JobFailed: { label: 'Job', resource: 'job' },
  CronJobFailed: { label: 'Scheduled job', resource: 'cronjob' },
  VolumeAlmostFull: { label: 'Volume', resource: 'pvc' },
  ServiceWithoutPods: { label: 'Service', resource: 'service' },
  IngressWithoutService: { label: 'Ingress', resource: 'ingress' },
  HTTPRouteWithoutService: { label: 'HTTP route', resource: 'httproute' },
  GRPCRouteWithoutService: { label: 'gRPC route', resource: 'grpcroute' },
  CertificateNotRenewed: { label: 'Certificate', resource: 'certificates.cert-manager.io' },
  IngressCertificateExpires: { label: 'Ingress', resource: 'ingress' },
  GatewayCertificateExpires: { label: 'Gateway', resource: 'gateways.gateway.networking.k8s.io' },
};

/** What an issue is about when it isn't a pod: "Job", "Volume" or "Ingress", for example. Empty for a pod. */
export const otherKind = (status?: string | null): string => OTHER_KINDS[status || '']?.label || '';

/** The command that shows what Kubernetes knows about the pod, or about what else has the problem. */
export const describeCommand = (issue: { pod_name: string; namespace?: string | null; status?: string | null }): string =>
  `kubectl describe ${OTHER_KINDS[issue.status || '']?.resource || 'pod'} ${issue.pod_name} -n ${issue.namespace || 'default'}`;
