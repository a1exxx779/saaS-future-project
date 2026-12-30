import React, { useState } from 'react';
import { ArrowRight, Server, Shield, Zap } from 'lucide-react';
import { soundFx } from '../utils/audioFx';
import CommandBlock from './CommandBlock';
import Modal from './Modal';
import useSystemStatus from '../hooks/useSystemStatus';
import { helmInstallCommand, standaloneAgentCommand, tokenSecretCommand } from '../utils/agentInstall';
import '../styles/dialogs.css';

// The token is typed at a hidden prompt into a Secret: never put in a command line (shell history, process list).
const DOCS_HELM_CMD = [
  '# Store the token in a Secret (pasted at a hidden prompt), then install the signed chart',
  tokenSecretCommand([helmInstallCommand({
    saasUrl: 'https://your-zelqora-host.example.com',
    clusterId: '<YOUR_CLUSTER_ID>',
    clusterName: 'Production-EKS-Cluster',
    profile: 'readonly',
    multiline: true,
  })]),
].join('\n');

const DOCS_STANDALONE_CMD = standaloneAgentCommand({ saasUrl: 'http://127.0.0.1:8000', clusterName: 'Production-Cluster' });
const DOCS_DAEMON_CMD = standaloneAgentCommand({ saasUrl: 'http://127.0.0.1:8000', clusterName: 'Private-VPC-Fleet', interval: 10 });

const TABS = [
  { id: 'quickstart', label: '1. Quickstart (Helm or script)', Icon: Zap, Content: Quickstart },
  { id: 'local', label: '2. Try it locally (KinD)', Icon: Server, Content: LocalCluster },
  { id: 'private', label: '3. Private networks', Icon: Shield, Content: PrivateNetworks },
];

export default function DocsModal({ onClose }: { onClose: () => void }) {
  const [tab, setTab] = useState('quickstart');
  const { apiDocs } = useSystemStatus();
  const { Content } = TABS.find(({ id }) => id === tab) || TABS[0];

  return (
    <Modal
      onClose={onClose}
      maxWidth="920px"
      ariaLabelledBy="docs-modal-title"
      headerContent={(
        <div>
          <h2 id="docs-modal-title">Setup guide</h2>
          <p className="zq-section-note">How to connect cloud, local and private clusters</p>
        </div>
      )}
    >
      <div className="zq-dialog-tabs" role="group" aria-label="Topics">
        {TABS.map(({ id, label, Icon }) => (
          <button key={id} type="button" aria-pressed={tab === id} onClick={() => { soundFx.playClick(); setTab(id); }}>
            <Icon size={16} aria-hidden="true" />
            <span>{label}</span>
          </button>
        ))}
      </div>

      <div className="zq-guide"><Content /></div>

      {/* The API's own documentation, on servers that have it */}
      {apiDocs && (
        <div className="zq-dialog-foot">
          <span className="zq-section-note">Building something on top of ZELQORA?</span>
          <a className="btn btn-secondary" href="/docs" target="_blank" rel="noopener noreferrer" onClick={() => soundFx.playClick()}>
            <span>Open the API docs</span>
            <ArrowRight size={14} aria-hidden="true" />
          </a>
        </div>
      )}
    </Modal>
  );
}

function Quickstart() {
  return (
    <>
      <section>
        <h3>Production clusters (AWS EKS, Google GKE, Azure AKS, self-managed)</h3>
        <p>
          Install the ZELQORA agent with Helm 3, or run it as a Python script. It sends its first report when it starts, then one every 30 seconds
          (every 15 as a script).
        </p>
      </section>
      <section>
        <h3>Option A: Helm 3 (recommended)</h3>
        <CommandBlock label="the Helm commands" command={DOCS_HELM_CMD} />
        <p>
          Each cluster has its own token (<code>zq_live_...</code>), from <strong>Clusters → Connect a cluster → Agent</strong>. It also shows
          these commands filled in for your cluster. The agent installs read-only: to let it apply fixes, set{' '}
          <code>rbac.profile=remediation-namespaced</code> with <code>{'rbac.remediationNamespaces={payments,web}'}</code>, or{' '}
          <code>rbac.profile=remediation</code> for every namespace. Both also need <code>actionSigningPublicKey</code>, which the commands shown there{' '}
          include.
        </p>
      </section>
      <section>
        <h3>Option B: Python script, without Helm</h3>
        <CommandBlock label="the script's commands" command={DOCS_STANDALONE_CMD} />
      </section>
      <section>
        <h3>Check that the agent runs</h3>
        <CommandBlock label="the command that checks the agent" command="kubectl get pods -n zelqora-system -l app=zelqora-agent" />
      </section>
    </>
  );
}

function LocalCluster() {
  return (
    <>
      <section>
        <h3>A local test cluster</h3>
        <p>Try ZELQORA with a Kubernetes cluster on your own computer (KinD) that has pods made to fail.</p>
      </section>
      <section>
        <h3>Step 1: Open Docker Desktop</h3>
        <p>Wait until its bottom left corner says <em>Engine running</em>.</p>
      </section>
      <section>
        <h3>Step 2: Start the cluster</h3>
        <CommandBlock label="the command that starts the cluster" command="npm run k8s:live" />
        <p>
          Takes about 15 seconds. It creates the cluster <code>zelqora-dev-fleet</code> with pods that fail: <code>auth-api</code> exits with an error, and{' '}
          <code>payment-processor</code> runs out of memory.
        </p>
      </section>
      <section>
        <h3>Step 3: Connect the agent</h3>
        <CommandBlock label="the command that connects the agent" command="npm run agent:live" />
        <p>Or run it yourself: <code>python agent.py --cluster=&quot;Local KinD Fleet&quot; --url=http://127.0.0.1:8000</code></p>
      </section>
      <section>
        <h3>Step 4: Stop it when you&apos;re done</h3>
        <CommandBlock label="the command that stops the cluster" command="npm run k8s:stop" />
      </section>
      <section>
        <h3>No Docker on your computer?</h3>
        <p>
          Click <strong>Connect a cluster → Demo cluster</strong> on the Clusters page for a simulated cluster with 3 nodes. It needs nothing installed.
        </p>
      </section>
    </>
  );
}

function PrivateNetworks() {
  return (
    <>
      <section>
        <h3>No open ports: the agent only calls out</h3>
        <p>
          For clusters in private networks and on-premises. The agent only makes <strong>outbound HTTPS requests</strong> to your ZELQORA address, so no
          port has to be opened to the cluster. If your firewall limits outgoing traffic, allow that address. A fully air-gapped cluster, with no route to
          ZELQORA, can&apos;t be connected.
        </p>
      </section>
      <section>
        <h3>Run the agent as a Python script (agent.py)</h3>
        <CommandBlock label="the script's commands" command={DOCS_DAEMON_CMD} />
      </section>
      <section>
        <h3>Options</h3>
        <ul>
          <li><code>--cluster</code>: the name shown in ZELQORA.</li>
          <li><code>--url</code>: the address of your ZELQORA server, for example <code>https://zelqora.yourcompany.com</code>.</li>
          <li>
            <code>CLUSTER_TOKEN</code> (environment variable): the cluster&apos;s own token, shown when you connect it. Don&apos;t pass it with <code>--token</code>:
            command lines are kept in shell history and shown in the process list.
          </li>
          <li><code>--interval</code>: seconds between reports (15 by default).</li>
        </ul>
      </section>
      <section>
        <h3>How fixes reach the cluster</h3>
        <p>
          With each report, the agent asks for approved fixes (more memory, a rolling restart, a rollback) and applies them with <code>kubectl</code>.
        </p>
      </section>
    </>
  );
}
