import { otherKind } from './problemKind';

/** What went wrong, for somebody who doesn't know the Kubernetes term. */
const WORDS: Record<string, string> = {
  CrashLoopBackOff: 'Keeps crashing',
  OOMKilled: 'Ran out of memory',
  ImagePullBackOff: 'Can’t download its image',
  ErrImagePull: 'Can’t download its image',
  ErrImageNeverPull: 'Its image isn’t on the node',
  InvalidImageName: 'Its image name isn’t valid',
  CreateContainerConfigError: 'Can’t start: a setting is missing or wrong',
  CreateContainerError: 'Can’t start',
  RunContainerError: 'Can’t start',
  ContainerCreating: 'Takes too long to start',
  InitNotFinished: 'Can’t start: a step before it isn’t finished',
  FailedMount: 'Can’t start: a volume isn’t there',
  FailedAttachVolume: 'Can’t start: a volume isn’t there',
  FailedCreatePodSandBox: 'Can’t start: its network isn’t ready',
  Pending: 'Waits for a node to run on',
  NotReady: 'Runs, but isn’t ready',
  Terminating: 'Stuck while being deleted',
  Error: 'Stopped with an error',
  TerminatedError: 'Stopped with an error',
  JobFailed: 'Job failed',
  CronJobFailed: 'Scheduled job failed',
  VolumeAlmostFull: 'Volume almost full',
  ServiceWithoutPods: 'Service leads to no ready pod',
  IngressWithoutService: 'Ingress points to a missing Service or port',
  HTTPRouteWithoutService: 'Route points to a missing Service or port',
  GRPCRouteWithoutService: 'Route points to a missing Service or port',
  CertificateNotRenewed: 'Certificate wasn’t issued or renewed',
  IngressCertificateExpires: 'Certificate needs replacing',
  GatewayCertificateExpires: 'Certificate needs replacing',
};

/** The statuses somebody may mean who types these words: what the pages show has to be found by searching for it. */
export function statusesFor(text: string): string[] {
  const words = text.trim().toLowerCase().replace(/'/g, '’');
  return words.length < 3 ? [] : Object.keys(WORDS).filter((status) => WORDS[status].toLowerCase().includes(words));
}

/** A failure in plain words, with the Kubernetes term to show next to them. One we have no words for stays as it is. */
export function problemWords(status: string): { title: string; term?: string } {
  const title: unknown = WORDS[status];
  if (typeof title !== 'string') return { title: status };
  // What isn't a pod's problem has no term in Kubernetes: the status is ours, and says the same.
  return otherKind(status) ? { title } : { title, term: status };
}
