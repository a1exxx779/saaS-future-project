import CommandBlock from './CommandBlock';
import { AGENT_LOG_COMMAND, AGENT_PODS_COMMAND } from '../utils/agentInstall';

const PODS: [shown: string, meaning: string][] = [
  ['No resources found', 'the agent isn’t installed. Run the Helm command again and read its last lines.'],
  ['CreateContainerConfigError', 'the token isn’t stored in this cluster. Run the command that stores it again.'],
  ['ImagePullBackOff or ErrImagePull', 'the cluster can’t download the agent from ghcr.io. Look at its firewall or proxy.'],
  ['Pending', 'no node has room for the agent.'],
  ['Running', 'the agent runs. Its log says the rest.'],
];

/** What to look at when an agent that should run doesn't report, with the commands. */
export default function FirstReportChecks() {
  const host = window.location.host;
  const log: typeof PODS = [
    ['HTTP 403', 'ZELQORA doesn’t accept the token. An admin replaces it in the cluster’s “Agent and token” tab. Then store the new one.'],
    ['timed out, refused or not known', `the cluster can’t reach ${host}. It needs outgoing HTTPS (port 443), or the address of your proxy.`],
    ['Couldn’t read the cluster', 'the agent may not list the pods. Installed with Helm, run the Helm command again. As a script, check that “kubectl get pods -A” works.'],
    ['Outbound telemetry pushed', `the report was sent, to the address in the same line. That has to be ${host}.`],
  ];
  const answers = (list: typeof PODS) => (
    <ul className="zq-checks">
      {list.map(([shown, meaning]) => <li key={shown}><strong>{shown}:</strong> {meaning}</li>)}
    </ul>
  );
  return (
    <div className="zq-stack">
      <div>
        <h4 className="zq-step-title">1. Installed with Helm: does the agent run?</h4>
        <CommandBlock label="the command that shows the agent’s pod" command={AGENT_PODS_COMMAND} testId="check-agent-pods" />
        {answers(PODS)}
      </div>
      <div>
        <h4 className="zq-step-title">2. What does the agent say?</h4>
        <CommandBlock label="the command that shows the agent’s log" command={AGENT_LOG_COMMAND} testId="check-agent-log" />
        <p className="zq-section-note">As a script, it writes the same lines in the terminal where it runs. It stops when that terminal closes.</p>
        {answers(log)}
      </div>
    </div>
  );
}
