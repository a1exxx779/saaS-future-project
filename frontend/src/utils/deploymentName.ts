/**
 * Deployment name from a pod name (payment-api-7b89f5d69-x92kl -> payment-api).
 * Same rule as infer_deployment_name in backend/app/agent/push_agent.py; keep the two in step.
 */
export function inferDeploymentName(podName: string | null | undefined): string {
  const name = String(podName || '');
  const parts = name.split('-');
  if (parts.length >= 3 && parts[parts.length - 1].length === 5 && [8, 9, 10].includes(parts[parts.length - 2].length)) {
    return parts.slice(0, -2).join('-');
  }
  const last = parts[parts.length - 1];
  if (parts.length >= 2 && (last.length === 5 || last.length === 6 || /^\d+$/.test(last))) {
    return parts.slice(0, -1).join('-');
  }
  return name;
}
