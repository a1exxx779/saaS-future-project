// The questions and answers on the Help page. Every statement here is about what the app does today: when
// behaviour changes, change the answer with it. `__tests__/faqContent.test.jsx` compares the numbers with the server.
//
// Text may use **bold** and `code`; nothing else is formatted.
import { AGENT_LOG_COMMAND, AGENT_PODS_COMMAND, AGENT_PROXY_SECRET, helmInstallCommand, proxySecretCommand, standaloneAgentCommand, tokenSecretCommand } from '../utils/agentInstall';

export type FaqCategoryId =
  | 'getting-started'
  | 'security'
  | 'accounts'
  | 'self-healing'
  | 'connectivity'
  | 'finops'
  | 'ai-copilot';

export interface FaqEntry {
  id: string;
  category: FaqCategoryId;
  question: string;
  /** Extra words the search finds the question by. */
  tags: string[];
  answer: string;
  bulletPoints?: string[];
  steps?: { title: string; code: string }[];
  tip?: string;
}

export const FAQ_CATEGORIES: Record<FaqCategoryId, string> = {
  'getting-started': 'Getting Started',
  security: 'Security & RBAC',
  accounts: 'Accounts & Plans',
  'self-healing': 'Self-Healing',
  connectivity: 'Connectivity',
  finops: 'Costs & Reports',
  'ai-copilot': 'AI Copilot',
};

const EXAMPLE_URL = 'https://your-zelqora.example';
const EXAMPLE_SIGNING_KEY = '<key shown when you connect the cluster>';

export const FAQ_DATA: FaqEntry[] = [
  // GETTING STARTED
  {
    id: 'connect-first-cluster',
    category: 'getting-started',
    question: 'How do I connect my first Kubernetes cluster?',
    tags: ['quickstart', 'helm', 'agent', 'yaml', 'connect', 'setup', 'install', 'eks', 'aks', 'gke', 'kind'],
    answer:
      'On the **Clusters** page, click **Connect a cluster**, name the cluster and register it. ZELQORA then shows a token and the install commands, already filled in with your address, cluster and signing key. Run those. The commands below are the same ones with example values, so you can see what they do first.',
    steps: [
      {
        title: 'Read-only (the default): watches and diagnoses, changes nothing',
        code: tokenSecretCommand([helmInstallCommand({ saasUrl: EXAMPLE_URL, clusterName: 'My-Cluster', profile: 'readonly', multiline: true })]),
      },
      {
        title: 'With fixes, only in the namespaces you list (create the Secret as above first)',
        code: helmInstallCommand({
          saasUrl: EXAMPLE_URL,
          clusterName: 'My-Cluster',
          profile: 'remediation-namespaced',
          namespaces: ['payments', 'web'],
          actionSigningPublicKey: EXAMPLE_SIGNING_KEY,
          multiline: true,
        }),
      },
      {
        title: 'Trying ZELQORA on your own computer: the agent as a script (needs python3 and kubectl)',
        code: standaloneAgentCommand({ saasUrl: 'http://127.0.0.1:8000', clusterName: 'My-Cluster' }),
      },
    ],
    tip: 'You paste the token at a hidden prompt, so it stays out of your shell history. The cluster fills in as soon as the agent sends its first report. The script runs with the permissions of your own kubeconfig.',
  },
  {
    id: 'first-report',
    category: 'getting-started',
    question: 'How long until a new cluster shows data, and what do I check when it doesn’t?',
    tags: ['connect', 'first report', 'waiting', 'agent', 'no report', 'troubleshooting', 'token', '403', 'firewall', 'interval', 'version'],
    answer:
      'The agent sends its first report as soon as it starts, normally within a minute of the last install command. With Helm it can take longer the first time, while the cluster downloads the agent. If nothing arrives after three minutes, the window that shows the commands also shows what to check. A cluster that never reported shows the same when you open it.',
    steps: [
      { title: 'Installed with Helm: does the agent run?', code: AGENT_PODS_COMMAND },
      { title: 'What does it say? (As a script, it says the same in its terminal)', code: AGENT_LOG_COMMAND },
    ],
    bulletPoints: [
      '**After that:** a report about every 30 seconds with Helm, every 15 as a script. The cluster’s window shows how often yours really arrive, once there were enough of them.',
      '**Problems:** a crash counts with the next report. A pod that can’t start counts after 2 minutes, or after 15 when Kubernetes gives no reason, as for a large image. A new pod that isn’t ready counts after 5 minutes, later when its own startup check allows more. One that was ready before counts after 2. An init container that hasn’t finished counts after 15. A Service that leads to no ready pod counts after 5, and so does an Ingress or route that points to a missing Service. A certificate counts from 21 days before it expires, or when a quarter of its time is left if that is later.',
      '**The agent’s version:** on the **Clusters** page, press **Show all details** to see it, and which clusters need an update. Open the cluster to see how.',
    ],
  },
  {
    id: 'demo-sandbox',
    category: 'getting-started',
    question: 'Can I try ZELQORA without a Kubernetes cluster?',
    tags: ['demo', 'sandbox', 'testing', 'simulation', 'mock', 'trial'],
    answer:
      'Yes. With no cluster yet, click **Add a demo cluster** on the **Overview**. Later, on the **Clusters** page, click **Connect a cluster**, choose **Demo cluster**, then **Add the demo cluster**. You get a made-up, healthy cluster with nodes, namespaces and their usage, to see how the pages look with data in them. Nothing in it fails, so there is no incident to try.',
    tip: 'Everything in a demo cluster is simulated, including the fixes. Demo clusters don’t count toward your plan’s limits.',
  },
  {
    id: '3d-galaxy-navigation',
    category: 'getting-started',
    question: 'How do I use the 3D view of my clusters?',
    tags: ['3d', 'map', 'controls', 'navigation', 'search', 'showcase', 'list'],
    answer:
      'Open **Clusters** in the menu, then **3D View** above the page. Each platform is a cluster: the tiles around it are its nodes, and the more pods it has, the more blocks stand on it. The edge of the platform and the mark beside the name show its health. Click a cluster to open it: each namespace is a district, each deployment a tower with a block for each pod, and the nodes stand around them.',
    bulletPoints: [
      '**Turn and zoom:** drag to turn, use the wheel to zoom, and hold Shift while dragging to move. The buttons under the picture do the same, and **Reset view** goes back.',
      '**Red lines:** each goes from a failing pod to the node it is on. Other connections aren’t drawn: the agent doesn’t report which node a healthy pod runs on, or which services talk to each other.',
      '**A dark platform** is a cluster that stopped reporting, or hasn’t reported yet. What it shows is from its last report.',
      '**Next problem** goes through the clusters that need a look. **Incidents and fixes** opens the cluster’s window.',
      '**List** shows the same as tables, for the keyboard, a screen reader or a small screen. Your browser remembers which one you chose.',
    ],
    tip: 'If the picture doesn’t move by itself, your system asks for less motion, or the computer is too slow to draw it all the time. It still turns, zooms and opens clusters.',
  },
  {
    id: 'overview-attention',
    category: 'getting-started',
    question: 'What does the headline on the Overview say?',
    tags: ['overview', 'headline', 'attention', 'urgent', 'dashboard', 'first', 'freshness'],
    answer:
      'How many problems need somebody. They are listed below it, the most urgent first, and the bright button opens the first one. A failure, its open incident and the fix proposed for it count as one problem.',
    bulletPoints: [
      '**First:** fixes that wait for approval, then critical problems, clusters without current data, and warnings.',
      '**Clusters too:** one that stopped reporting, never reported, or has a node that isn’t ready is listed as well.',
      '**“Nothing needs you now”** appears only when every list loaded, every cluster is healthy and every report is recent. Otherwise the headline says which clusters don’t report, or that it can’t tell.',
      '**The clusters below:** each has the color of its worst problem. One that stopped reporting says when it last did.',
    ],
  },
  {
    id: 'command-palette',
    category: 'getting-started',
    question: 'What is the fastest way to a page or a cluster?',
    tags: ['shortcut', 'keyboard', 'ctrl', 'search', 'navigation', 'palette', 'find'],
    answer:
      'Press **Ctrl+K** (**⌘K** on a Mac), or the button in the search box at the top. Type a part of the name of a page, a cluster or an action and press **Enter**.',
    bulletPoints: [
      '**Without typing:** it lists the clusters that need attention, what you can do, and every page.',
      '**Only what you may do:** connecting a cluster needs an operator or admin.',
      '**It changes nothing by itself:** it opens the cluster. A fix is still started there, and asks for approval when the cluster’s rules say so.',
      '**Other text:** the last entries search the incidents, what is failing or the clusters for what you typed.',
    ],
  },
  {
    id: 'keyboard',
    category: 'getting-started',
    question: 'Can I use ZELQORA from the keyboard?',
    tags: ['shortcut', 'keys', 'keyboard', 'accessibility', 'screen reader', 'speech', 'hotkey'],
    answer: 'Yes, all of it. Press **?** to see every key.',
    bulletPoints: [
      '**In a list:** **J** and **K** move to the next and the previous row, **Enter** opens it.',
      '**To a page:** **G**, then a letter: **I** for Incidents, **A** for Approvals, **C** for Clusters. The list shows the others.',
      '**Past the menu:** the first press of **Tab** on a page offers “Skip to the content”.',
      '**No surprises:** these keys do nothing while you type or while a dialog is open. You can turn them off in the same list, for example if you use speech input.',
    ],
  },
  {
    id: 'health-colors',
    category: 'getting-started',
    question: 'What do the cluster colors mean?',
    tags: ['status', 'colors', 'health', 'warning', 'critical', 'healthy', 'offline', 'green', 'amber', 'red', 'grey'],
    answer: 'A cluster has the color of its worst problem in the agent’s latest report, on every page. How long ago that report came counts too. A failure is a failing pod, a failed job, a volume that is almost full, a Service that leads to no ready pod, an Ingress or route that points to a missing Service, or a certificate that expires soon or couldn’t be renewed:',
    bulletPoints: [
      '**Healthy (green):** nothing is failing.',
      '**Warning (amber):** 1 to 3 failures of another kind, or no report for more than 45 seconds.',
      '**Critical (red):** a pod keeps crashing or ran out of memory, a node isn’t ready, or there are 4 or more failures.',
      '**Offline (grey):** no report for 90 seconds or more.',
      '**No report yet (grey, on the Overview):** the cluster was added, but its agent has never reported.',
    ],
    tip: 'On the Overview an open incident counts too, also one that came from another tool, such as Alertmanager.',
  },

  // SECURITY
  {
    id: 'rce-and-security',
    category: 'security',
    question: 'Can ZELQORA run commands in my cluster (Remote Code Execution)?',
    tags: ['security', 'rce', 'backdoor', 'ciso', 'infosec', 'whitelist', 'allowlist', 'exec', 'shell', 'terminal'],
    answer:
      '**No.** There is no way to send the agent a command, a script or a `kubectl exec`. It knows a fixed list of changes and refuses everything else. With the default read-only install it can’t make even these:',
    bulletPoints: [
      '**Restart** a workload, the way `kubectl rollout restart` does.',
      '**Raise the memory limit** of a container that ran out of memory, or **lower a CPU or memory request** that no node can satisfy.',
      '**Roll back** a workload to an earlier version.',
      '**Delete a pod**, only when a Deployment, StatefulSet or DaemonSet will replace it.',
      '**Clear the finalizers** of a pod that is stuck deleting.',
      '**Run a failed job again**, or make a volume bigger that is almost full. These two always wait for approval.',
      '**Restart the cluster’s DNS (CoreDNS)**, or **change the number of copies** in a runbook. Both are off until an admin allows them for the cluster.',
    ],
    tip: 'ZELQORA has no terminal into your cluster either. For anything deeper than its pages show, use your own `kubectl`.',
  },
  {
    id: 'signed-fixes',
    category: 'security',
    question: 'What stops somebody else from sending fixes to my agent?',
    tags: ['signature', 'ed25519', 'signed', 'key', 'replay', 'token', 'tls', 'https'],
    answer:
      'Every fix is signed by the ZELQORA server, and the agent checks the signature before it does anything. The private key is kept outside the database, so a stolen copy of the database isn’t enough to change a cluster. The agent refuses a fix that:',
    bulletPoints: [
      'isn’t signed with the key you installed the agent with;',
      'was made for another cluster’s token;',
      'has expired (after 15 minutes, unless the operator of your ZELQORA server changed it);',
      'was already used once.',
    ],
    tip: 'An agent installed without the key still reports, but runs no fixes. An admin can replace a cluster’s token at any time; the old one stops working at once.',
  },
  {
    id: 'secrets-and-pii',
    category: 'security',
    question: 'What does the agent read and send? Can it see our Secrets?',
    tags: ['secrets', 'privacy', 'pii', 'gdpr', 'rbac', 'configmaps', 'logs', 'permissions', 'data', 'masking', 'redaction'],
    answer:
      '**The Helm chart gives the agent no permission to read Kubernetes Secrets.** It can’t open volumes or databases either. This is what it works with:',
    bulletPoints: [
      '**Sent:** the names, status, images and resource numbers of nodes, pods, workloads, jobs, namespaces and storage claims, how full volumes are, the labels and ports of Services that lead to no ready pod, the web addresses that don’t work because of a problem, when a certificate that is a problem expires, plus the results of the security checks.',
      '**Sent only for failing pods and failed jobs:** their latest events and up to 35 lines of the failing container’s log. Passwords, tokens and keys in common forms are masked in the log, the error messages and the events before they leave the cluster: `password=…`, JSON fields, database addresses, cloud keys and private keys. The server masks them again before it stores them.',
      '**Never sent:** the contents of ConfigMaps. The agent makes a SHA-256 fingerprint of them in the cluster and sends only that, to notice changes.',
    ],
    tip: 'Masking recognizes common patterns, not every secret: a password in the middle of a sentence, for example, can get through. The safest rule is still not to write secrets to logs. Agents before 1.14.0 mask only the log before it leaves the cluster, so keep the agent up to date.',
  },
  {
    id: 'outbound-vs-inbound',
    category: 'security',
    question: 'Do I have to open a port for ZELQORA?',
    tags: ['egress', 'inbound', 'outbound', 'firewall', 'ports', 'vpn', 'nat'],
    answer:
      'No. The agent makes the connection, from your cluster to ZELQORA over HTTPS. It sends a report every 30 seconds (every 15 as a script) and gets any fix waiting for it in the reply. Nothing in your cluster listens for connections from ZELQORA, and ZELQORA doesn’t need the address of your cluster.\n\nInside your cluster, the agent reads from the Kubernetes API and the nodes. About once an hour it also opens the HTTPS addresses of your Ingresses and Gateways, only to read when their certificates expire: it sends them nothing. `--set checkAddressCertificates=false` in the agent’s Helm command turns that off.',
  },
  {
    id: 'data-protection',
    category: 'security',
    question: 'Who can see our data in ZELQORA, and how is it stored?',
    tags: ['tenant', 'isolation', 'encryption', 'bcrypt', 'retention', 'organization', 'storage', 'privacy', 'cookie', 'session'],
    answer: 'Only the members of your organization, and the people who operate the ZELQORA server.',
    bulletPoints: [
      '**Separate organizations:** every cluster, incident and setting belongs to one organization. Another organization’s users are told it doesn’t exist.',
      '**Encrypted in the database:** the keys and tokens you save, such as AI keys, webhook addresses, single sign-on secrets and two-factor secrets.',
      '**Never stored readable:** your password and your agents’ tokens. Only hashes of them are kept.',
      '**In your browser:** what keeps you signed in, for a week after your last visit, is in a cookie that scripts on the page can’t read. Signing out ends it on the server too.',
      '**Deleted by itself:** CPU and memory history after 7 days; resolved incidents, entries in incident timelines and finished fixes after 30 days. Open incidents, your settings and the audit log stay.',
      '**Yours to take or delete:** under **Settings**, **Your data**, an admin can download all data as one file, and delete the organization with everything in it.',
    ],
  },
  {
    id: 'audit-log',
    category: 'security',
    question: 'What is in the audit log, and can somebody change it?',
    tags: ['audit', 'siem', 'splunk', 'export', 'hash', 'chain', 'tamper', 'compliance', 'webhook'],
    answer:
      'It records sign-ins, changes to members, clusters and settings, and every fix that was asked for, approved, rejected or run: who, what, when and from which address.',
    bulletPoints: [
      '**Protected:** the database refuses to change or delete entries, and each entry is chained to the one before it. Editing one breaks the chain, and the whole chain is checked every day. The log goes only when an admin deletes the whole organization.',
      '**Check it yourself:** the **Audit Log** page verifies the chain when you ask.',
      '**Send it on:** admins can export it to Splunk or to a signed webhook, on the same page.',
    ],
  },
  {
    id: 'security-checks',
    category: 'security',
    question: 'What do the security checks look for?',
    tags: ['pod security standards', 'cis', 'nsa', 'trivy', 'vulnerabilities', 'cve', 'score', 'privileged', 'posture'],
    answer: '**Security checks**, in your account menu at the top right, opens the results for your clusters, with a score from 0 to 100.',
    bulletPoints: [
      '**Built in:** four checks from the Kubernetes Pod Security Standards (privileged containers, the node’s network, the node’s processes, running as root) and two good practices (resource limits, fixed image versions).',
      '**With Trivy Operator in your cluster:** vulnerable images, failed configuration checks and its compliance reports, such as the CIS benchmark, are shown too.',
    ],
    tip: 'The built-in checks are not a CIS benchmark or a full audit. The installed agent never starts a scan itself; it reads the results Trivy Operator already has.',
  },
  {
    id: 'verify-agent',
    category: 'security',
    question: 'How do I check that the agent I install is genuine?',
    tags: ['cosign', 'sbom', 'supply chain', 'signature', 'image', 'provenance', 'sigstore'],
    answer:
      'Every released image and Helm chart is signed. Check one with `cosign` before you install it, with your version in place of `<version>`. The images also carry a list of their contents (SBOM) and a record of how they were built.',
    steps: [
      {
        title: 'Verify the agent image',
        code: [
          'cosign verify ghcr.io/a1exxx779/saas-future-project/agent:<version> \\',
          "  --certificate-identity-regexp '^https://github.com/a1exxx779/saaS-future-project/' \\",
          '  --certificate-oidc-issuer https://token.actions.githubusercontent.com',
        ].join('\n'),
      },
    ],
    tip: 'The agent’s container runs as a normal user, with a read-only file system and no extra privileges.',
  },

  // ACCOUNTS
  {
    id: 'team-and-roles',
    category: 'accounts',
    question: 'How do I add my team, and what may each person do?',
    tags: ['invite', 'users', 'roles', 'viewer', 'operator', 'admin', 'members', 'rbac', 'team', 'teams'],
    answer: 'An admin invites people under **Settings**, **People**, by email or with an invite token to pass on. Each person has one of three roles:',
    bulletPoints: [
      '**Viewer:** sees everything in the organization except the admin settings, and changes nothing.',
      '**Operator:** also connects clusters, runs and approves fixes, and runs runbooks.',
      '**Admin:** also manages members, sign-in, AI, alerts, runbooks and each cluster’s fix rules.',
      '**Only some clusters:** an admin can limit a viewer or an operator to chosen clusters, under **Settings**, **People** or already in the invite. They then see nothing of the others: no incidents, costs, reports, alerts or chat answers about them. Somebody who is limited can’t connect a cluster. An admin always sees all of them.',
      '**Teams:** give several people the same role and clusters at once, under **Settings**, **People**. The role counts only for the team’s own clusters, so somebody can be an operator of one team’s clusters and only look at another’s. ZELQORA says whose access changes before you save.',
    ],
  },
  {
    id: 'sign-in-options',
    category: 'accounts',
    question: 'Can we use two-factor or single sign-on?',
    tags: ['mfa', '2fa', 'totp', 'sso', 'saml', 'oidc', 'scim', 'okta', 'entra', 'login', 'provisioning', 'groups', 'roles'],
    answer: 'Yes, both:',
    bulletPoints: [
      '**Two-factor:** turn it on under **Settings**, **Your account**, with an authenticator app. Admins can require it for everybody who signs in with a password, under **Sign-in**.',
      '**Single sign-on:** admins connect an OpenID Connect or SAML 2.0 identity provider under **Settings**, **Sign-in**.',
      '**Automatic accounts (SCIM 2.0):** your identity provider can create, update and suspend users, and send its groups. An admin chooses in ZELQORA which role each group gives, and for which clusters. Members get it when they join and lose it when they leave.',
    ],
  },
  {
    id: 'api-keys',
    category: 'accounts',
    question: 'Can our own scripts and dashboards read ZELQORA?',
    tags: ['api', 'key', 'keys', 'token', 'script', 'automation', 'dashboard', 'grafana', 'curl', 'openapi', 'rest', 'integration'],
    answer: 'Yes, with an API key. An admin makes one under **Settings**, **Your data**.',
    bulletPoints: [
      '**What it reads:** your clusters, incidents, fixes and costs, for all clusters or the ones you choose.',
      '**It only reads:** a key can’t approve or start a fix, or change a setting. A person decides that.',
      '**It ends:** after a year at most, and you can withdraw it at any time. It is shown once; ZELQORA keeps only a hash of it.',
      '**How to use it:** the card with the keys has an example to copy and the list of addresses. Each key may ask 120 times a minute.',
      'The audit log says who made or withdrew a key, and from which addresses it was used.',
    ],
  },
  {
    id: 'password-help',
    category: 'accounts',
    question: 'How do I change or reset my password?',
    tags: ['forgot', 'password', 'reset', 'email', 'change', 'lockout', 'locked'],
    answer:
      'To change it, open **Settings**, **Your account**. If you forgot it, use **Forgot password?** when you sign in: you get an email with a link that works once, for an hour. Either way, your other devices are signed out. Passwords need at least 12 characters.',
    tip: 'No email? Your ZELQORA server may have no mail service set up, or your account may use single sign-on. Ask your admin.',
  },
  {
    id: 'plan-limits',
    category: 'accounts',
    question: 'What are the limits of each plan?',
    tags: ['plan', 'free', 'pro', 'enterprise', 'limits', 'nodes', 'clusters', 'users', 'price', 'billing'],
    answer: 'Admins see their plan and how much of it is used under **Settings**, **Plan**.',
    bulletPoints: [
      '**Free:** 1 cluster, 10 nodes, 3 users.',
      '**Pro:** 10 clusters, 50 nodes, 25 users.',
      '**Enterprise:** no limits.',
    ],
    tip: 'Nodes are counted across all your clusters. Reaching a limit never disconnects anything: a cluster that grows past it is still monitored, but you can’t connect another. To change plan, ask whoever runs your ZELQORA server.',
  },

  // SELF-HEALING
  {
    id: 'self-healing-tailored-scenarios',
    category: 'self-healing',
    question: 'Which errors does Self-Heal fix, and what does it do for each?',
    tags: ['scenarios', 'oom', 'exit 137', 'imagepullbackoff', 'finalizers', 'terminating', 'pending', 'unschedulable', 'insufficient cpu', 'requests', 'crashloop', 'not ready', 'readiness', 'failedmount', 'job', 'cronjob', 'volume', 'disk full', 'self-healing'],
    answer:
      'Every failure shows what is wrong and what the button will do before you click. Where no automatic fix would help, the button is disabled and ZELQORA says what to do instead:',
    bulletPoints: [
      '**Out of memory (OOMKilled):** raises the memory limit of the crashing container by 50%, and by at least 256 MB, but never above what the largest node can give, then replaces the pods. With agent 1.24.0 or newer you see the new limit before you approve it. An app without a memory limit has none to raise, so ZELQORA says what to do instead. An app that was killed (exit code `137`) without Kubernetes calling it out of memory gets no raise: something else stopped it. If a raise already happened twice in 24 hours, it stops and says so: that usually means a memory leak.',
      '**Image can’t be downloaded (ImagePullBackOff / ErrImagePull):** rolls back to the last version that worked. If the registry refuses the login, or there is no earlier version, it tells you to fix the image or pull secret instead.',
      '**Crash loop after a new version:** when a new version crashes and never ran without errors, rolls back to the last version that worked, skipping others that crashed.',
      '**A new version that never starts working:** the app runs but never becomes ready, a secret, config map or storage claim it needs is missing, or its start command is wrong. If the version never ran without errors, rolls back to the last version that worked. For an app that isn’t ready it always asks first, because the app may only be slow.',
      '**Other crash loops:** offers a restart, and says plainly that it only helps if the cause was temporary. The last error from the logs is shown. After a restart that didn’t help, it isn’t offered again for an hour.',
      '**Stuck deleting (Terminating):** clears the pod’s finalizers, after asking you to confirm. When ZELQORA proposes this one itself, it always waits for approval.',
      '**Asks for more than any node has:** the app waits forever (Pending). If its working copies were measured, ZELQORA proposes the request that is enough for what they really used, and always asks first. Without a measurement (it needs metrics-server) it explains the problem and proposes no number.',
      '**Asks for much more than it uses:** nothing is broken, but it costs money. An operator can propose a lower request on the **Costs** page. It always waits for approval.',
      '**No automatic fix:** waiting for a node for another reason (Pending), a volume that can’t be attached, an init container that never finishes, a lost node, a missing secret or failing health check that no new version caused, and pods that don’t belong to a Deployment, StatefulSet or DaemonSet. A restart can’t fix these, so ZELQORA shows the cause and a command to start from.',
      '**Failed jobs and full volumes:** ZELQORA reports a job that Kubernetes gave up on or that failed three times, a CronJob whose last run failed, and a volume from 90% full. It shows the cause, the log and what to do. It can run the job again, as a new job, or make the volume bigger by half when its storage allows that. Both always wait for approval, also when you start them: some jobs must not run twice, and a volume can’t be made smaller again. After somebody rejects one, or when it didn’t help, ZELQORA doesn’t propose it again for the same incident. Where it can’t tell how full a volume is, the cluster’s window says why.',
      '**A Service that leads to no ready pod:** its callers get no answer, and Kubernetes doesn’t call that an error. ZELQORA says why: no pod has the labels it looks for, its pods weren’t created or aren’t ready, or they have no port of the name it uses. It proposes no fix, because only you know which side is wrong. An app scaled to zero is no problem. When the app itself crashes, its own incident names the Service. Whether anything listens on a port given as a number, Kubernetes doesn’t say, and neither can ZELQORA.',
      '**A web address that leads nowhere:** an Ingress or a Gateway API route (HTTPRoute, GRPCRoute) that points to a Service or a port that doesn’t exist. ZELQORA names the address and, when one is close, the Service that was probably meant. It proposes no fix. When the Service exists but has no ready pod, there is one incident, the Service’s or its app’s, and it names the addresses. Routes of other programs, such as Istio’s VirtualService, Traefik’s IngressRoute or OpenShift’s Route, aren’t checked.',
      '**A certificate that expires:** ZELQORA reports one that cert-manager couldn’t issue or renew, with what cert-manager says about it. For other certificates, the agent opens the HTTPS addresses of your Ingresses and Gateways and reads the date from the certificate they show. It never reads the Secret with the certificate. It proposes no fix, because what stops a renewal is usually outside the cluster. When the agent can’t open an address, the cluster’s window says so.',
    ],
  },
  {
    id: 'approvals',
    category: 'self-healing',
    question: 'Does ZELQORA ever change my cluster on its own?',
    tags: ['approval', 'approve', 'auto', 'automatic', 'policy', 'dry run', 'slack', 'permissions', 'readonly'],
    answer:
      '**Not unless you set it up that way.** A new agent is read-only. Once you give it permission to fix things, an admin chooses the rules for each cluster under **Automation**, on the **Rules** page:',
    bulletPoints: [
      '**No rules saved yet:** a fix an operator clicks runs directly, except running a job again, making a volume bigger and lowering a request to save costs. A fix ZELQORA proposes waits for approval.',
      '**Ask first:** every fix waits for approval, clicked ones too.',
      '**Run without asking:** fixes run at once. Running a job again, making a volume bigger and lowering a request to save costs always wait, and so do clearing finalizers, lower requests and runbooks that ZELQORA proposes.',
      '**No fixes:** ZELQORA changes nothing.',
      '**Before you approve:** the **Approvals** page links to the incident and shows what would change, what your users would notice, how it can be undone, and the result of a dry run that Kubernetes checks without changing anything.',
      '**If you reject a fix:** nothing changes, and ZELQORA doesn’t propose it again while the incident is open. For an app, that lasts at least 24 hours, or until it runs a new version. An operator can still start it.',
    ],
    tip: 'ZELQORA proposes fixes by itself only when your organization has its own AI connected and Prepare fixes automatically is on (Settings, AI and data sources). The rules also limit which fixes and namespaces are allowed, and how many run in an hour (6 by default). A fix nobody approves within 24 hours expires, and so does one whose error went away or whose workload was updated meanwhile.',
  },
  {
    id: 'self-healing-cluster-safety',
    category: 'self-healing',
    question: 'Could a fix cause downtime?',
    tags: ['safety', 'pdb', 'rolling restart', 'downtime', 'rbac', 'idempotency', 'guardrails', 'blast-radius', 'undo', 'rollback'],
    answer: '**It can, for an app that runs a single copy**, and ZELQORA tells you which case applies before you click:',
    bulletPoints: [
      '**Two or more ready copies:** with the usual rolling update, the others keep serving while each pod is replaced.',
      '**A single copy:** requests in progress can fail during the swap, and if the new copy doesn’t start, the app is down until the change is undone.',
      '**The `Recreate` strategy:** Kubernetes stops every copy before starting new ones, so there is always a short outage.',
      '**If it goes wrong:** when the new pods of a restart, a memory raise or a lower request don’t become ready in time, the agent undoes the change. It doesn’t undo a rollback, a deleted pod or cleared finalizers. A job that ran again and a bigger volume can’t be undone.',
      '**One at a time:** only one fix can be open per workload, so clicking twice doesn’t run it twice.',
      '**Off limits:** `kube-system` and the other system namespaces, unless an admin lists them. The Helm chart gives the agent no permission to delete namespaces, workloads or storage.',
    ],
    tip: 'After a fix, ZELQORA watches the workload for 15 minutes and tells you if the error comes back.',
  },
  {
    id: 'runbooks',
    category: 'self-healing',
    question: 'Can we define our own fixes?',
    tags: ['runbook', 'custom', 'steps', 'scale', 'playbook', 'automation'],
    answer:
      'Yes, with **Runbooks**, under **Automation**. An admin builds one from up to 10 steps: restart, roll back, raise memory, change the number of copies, delete the pod, wait, or check that the pods are healthy. No step can run a command of your own.',
    bulletPoints: [
      '**Ready-made ones to start from:** the **Runbooks** page offers some for common failures, such as an app that hangs or runs out of memory. You can change everything before you save one.',
      '**Same rules as any fix:** the cluster’s approval rules, permissions and limits apply, and the run stops at the first step that fails.',
      '**Linked to an error:** a runbook can be proposed instead of the built-in fix, for example for every out-of-memory error. A proposed runbook always waits for approval.',
    ],
    tip: 'Changing the number of copies is off until an admin allows it for the cluster on the Rules page.',
  },
  {
    id: 'self-healing-deterministic-engine',
    category: 'self-healing',
    question: 'How does ZELQORA find the cause without an external AI?',
    tags: ['deterministic', 'exitcode', 'kubelet', 'accuracy', 'offline', 'rules', 'detection'],
    answer:
      'Kubernetes records why a container failed, such as `OOMKilled` with exit code `137`, or `ImagePullBackOff`. ZELQORA’s built-in rules read that status, the pod’s events, its last log lines and the state of the rollout. An optional AI model can add a deeper explanation, but these rules always choose the fix.',
  },
  {
    id: 'gitops-argocd-drift',
    category: 'self-healing',
    question: 'Does ZELQORA work with GitOps tools like Argo CD or Flux?',
    tags: ['gitops', 'argocd', 'flux', 'drift', 'sync', 'git', 'pull request', 'merge request'],
    answer: 'It shows where your clusters differ from Git, and can send some fixes to your repository as a pull request. It never merges one or applies your repository for you.',
    bulletPoints: [
      '**Drift:** the **GitOps Drift** page compares the images and the number of copies that are running with the manifests in the Git repository you connect. Until one is connected and readable, it shows no result. An admin can change its settings or remove it on the same page.',
      '**Several repositories:** an admin can connect up to 10, each with its own branch, folder and access token. In its settings, choose the clusters it describes, so that ZELQORA compares it with those only. To use two folders of one repository, connect it twice.',
      '**What it reads:** repositories on GitHub, GitLab, Bitbucket, Azure DevOps and other Git servers on the internet, over https. It follows Kustomize overlays and their bases in the same repository, Helm charts and plain YAML files. The page names the parts it couldn’t read.',
      '**Helm charts:** connect the chart’s folder, or the values file of one environment, such as `charts/web/values-prod.yaml`. ZELQORA works out what the chart makes with those values. It doesn’t download other charts, so keep the ones yours needs in its `charts` folder. It also doesn’t see values that are set elsewhere, for example in an Argo CD Application, a Flux HelmRelease or with `--set`.',
      '**Private repositories:** enter an access token that can only read the code: “Contents: read” on GitHub, `read_repository` on GitLab, `read:repository:bitbucket` on Bitbucket, “Code: Read” on Azure DevOps. It is stored encrypted and sent only to the repository’s own server.',
      '**Getting back to Git:** each difference comes with a command to copy and run yourself.',
      '**Fixes as pull requests:** off until an admin switches it on in the repository’s settings, on the **GitOps Drift** page. A fix that raises a memory limit, lowers a CPU or memory request, makes a volume bigger or rolls an app back then has the button **Send to Git instead**, or **Send to Git too** once it ran. You see the exact lines first. ZELQORA looks for the app in every repository of its cluster, and lets you choose when more than one has it. It pushes them as a new branch, and your team reviews and merges it as usual. The fix ends once the change runs in the cluster and the error is gone.',
      '**Rollbacks in Git:** the pull request puts the earlier image back. When the two versions also differ in something else, such as environment variables, ZELQORA says so instead: undo that release in Git yourself, for example with `git revert`. This needs agent 1.23.0 or newer, and works for Deployments.',
      '**Fixes in a Helm chart:** the pull request changes the one value that decides it, and only when nothing else that the chart makes changes with it. Two apps that share the value are an example: ZELQORA then says so, and you decide. With a values file connected, only that file is changed.',
      '**What pull requests need:** plain YAML files, a Kustomize overlay or a Helm chart, and a token that may write: “Contents” and “Pull requests” (read and write) on GitHub, `write_repository` on GitLab, `write:repository:bitbucket` on Bitbucket, “Code: Read & write” on Azure DevOps. On the last two, you open the pull request yourself with one click.',
      '**Argo CD and Flux:** connect them on the same page to see the sync status of your applications.',
    ],
    tip: 'A fix that you approve changes the running cluster, not Git. Send it to Git too, or put the same change in your repository yourself: otherwise Argo CD or Flux may set it back.',
  },

  // CONNECTIVITY
  {
    id: 'airgapped-proxies',
    category: 'connectivity',
    question: 'Does it work with private, on-premises or air-gapped clusters?',
    tags: ['airgap', 'air-gapped', 'proxy', 'on-prem', 'bare-metal', 'vpc', 'nat', 'private', 'kubeconfig'],
    answer: 'It works with any cluster that can reach your ZELQORA address over HTTPS, wherever it runs.',
    bulletPoints: [
      '**Private and on-premises:** yes. Outgoing HTTPS is enough, also from behind NAT.',
      '**Fully air-gapped:** no, not while the cluster has no route to the ZELQORA server.',
      '**Company proxy:** yes, the agent can go through one. The next question shows how.',
      '**Kubeconfig instead of the agent:** only where the operator of the ZELQORA server allows it, and read-only. ZELQORA doesn’t keep cluster credentials otherwise.',
    ],
  },
  {
    id: 'agent-proxy',
    category: 'connectivity',
    question: 'My cluster reaches the internet only through a proxy. How do I connect it?',
    tags: ['proxy', 'HTTPS_PROXY', 'NO_PROXY', 'corporate', 'company', 'firewall', 'install', 'helm', 'password', '407'],
    answer:
      'Enter the proxy’s address where **Connect a cluster** shows the install commands, and they include it. The agent then connects to ZELQORA through the proxy, and still reads your cluster directly. For a cluster that is already connected, these are the commands:',
    steps: [
      {
        title: 'Without a password: the address is part of the Helm command',
        code: helmInstallCommand({ saasUrl: EXAMPLE_URL, clusterName: 'My-Cluster', proxyUrl: 'http://proxy.example.com:3128', multiline: true }),
      },
      { title: 'With a password: first store the address in a Secret (it asks for it, and doesn’t show it)', code: proxySecretCommand() },
      {
        title: 'Then name that Secret in the Helm command',
        code: helmInstallCommand({ saasUrl: EXAMPLE_URL, clusterName: 'My-Cluster', proxySecret: AGENT_PROXY_SECRET, multiline: true }),
      },
    ],
    bulletPoints: [
      '**Special characters in the password** are written as in any web address, for example `%40` for `@`.',
      '**A proxy that decrypts HTTPS** has to leave your ZELQORA address alone: the agent doesn’t accept the proxy’s own certificate.',
      '**The agent run as a script** uses `HTTPS_PROXY` and `NO_PROXY` from your terminal, like `kubectl`.',
    ],
  },
  {
    id: 'agent-disconnect-sentinel',
    category: 'connectivity',
    question: 'What happens if the agent stops or loses its connection?',
    tags: ['disconnect', 'offline', 'heartbeat', 'alert', 'timeout', 'troubleshoot'],
    answer:
      'After 45 seconds without a report the cluster turns amber, and from 90 seconds it is shown as **Offline**. ZELQORA then alerts the destinations that asked for it. Your apps aren’t affected, and the cluster comes back by itself with the next report.',
    steps: [
      {
        title: 'Check the agent (installed with Helm)',
        code: 'kubectl -n zelqora-system get pods\nkubectl -n zelqora-system logs deployment/zelqora-agent --tail=50',
      },
    ],
  },
  {
    id: 'alert-destinations',
    category: 'connectivity',
    question: 'Where can ZELQORA send alerts?',
    tags: ['alerts', 'slack', 'teams', 'discord', 'webhook', 'email', 'notifications'],
    answer:
      'To Slack, Microsoft Teams, Discord, email, or your own signed webhook. Admins add destinations on the **Alerts** page and choose, for each one, the clusters, the lowest severity, and whether it gets new incidents, offline agents or both.\n\nAn alert says what broke, where, when it was detected and the likely cause, and links to the incident. An alert about a silent agent links to its cluster. Opening a link needs a sign-in.',
    tip: 'The same alert is sent at most once every 5 minutes. Email needs a mail service on the ZELQORA server.',
  },
  {
    id: 'incident-history',
    category: 'connectivity',
    question: 'Where do I see current and past incidents?',
    tags: ['incidents', 'history', 'timeline', 'owner', 'on-call', 'postmortem', 'filter'],
    answer:
      'On the **Incidents** page. It starts with the open ones. Filter by time, cluster, namespace, severity or owner, or type in the search box at the top. An incident of a crashing pod closes once the pod has run for 5 minutes without a crash, or at once when a fix was verified or the pod is gone. Select an incident for its likely cause and everything that happened to it, in order. Resolved incidents are deleted after 30 days.',
    tip: 'Operators and admins can claim an incident, so others see who has it. Its page has its own link to share with your team, and a postmortem to download.',
  },
  {
    id: 'what-changed',
    category: 'connectivity',
    question: 'How do I see what changed in a cluster?',
    tags: ['history', 'timeline', 'changes', 'cpu', 'memory', 'deployment', 'chart', '24 hours'],
    answer:
      'Open the cluster and choose **History**. One time line shows its last 24 hours: CPU and memory, and under them the incidents, the workload changes (new images, rollouts, ConfigMaps and pod settings) and the fixes. The same is in a table, where each incident links to its page.\n\nWhere the agent didn’t report, the lines stop and the page says from when to when. CPU and memory are a share of what the pods ask for, and need metrics-server in the cluster.',
    tip: 'The time line lists the latest 50 changes and 10 fixes. If a busy day has more, it says how far back they go.',
  },
  {
    id: 'share-a-view',
    category: 'connectivity',
    question: 'Can I send a colleague what I am looking at?',
    tags: ['link', 'share', 'address', 'url', 'filter', 'bookmark', 'reload', 'back'],
    answer:
      'Yes, copy the address from the browser. It says which page, search, filter, sorting and page number you see, and which cluster is open at which tab. A reload keeps them too, and Back closes an open cluster.\n\nThe link gives nobody access: your colleague signs in first, and sees it only as a member of your organization.',
    tip: 'The sorting of the short tables on the pages of Settings isn’t in the address.',
  },

  // COSTS & REPORTS
  {
    id: 'finops-cost-calculation',
    category: 'finops',
    question: 'How is wasted cloud spend worked out?',
    tags: ['finops', 'cost', 'savings', 'cpu', 'memory', 'pricing', 'idle', 'pvc', 'opencost', 'metrics-server'],
    answer: 'It is an estimate from each cluster’s latest report, not your cloud bill:',
    bulletPoints: [
      '**CPU and memory:** a namespace is listed when it asks for more than twice what it uses. The difference is priced per month.',
      '**Storage:** volume claims that no pod uses, or that never got a volume, are listed with their monthly cost.',
      '**Prices:** list prices for AWS, Azure and Google Cloud. An admin can switch on live prices, or connect OpenCost for your own rates.',
      '**Which cloud:** the agent (1.14.0 or later) reads it from the cluster’s nodes. When the nodes don’t say, the provider chosen when the cluster was added counts.',
    ],
    tip: 'Usage comes from metrics-server. Without it in the cluster, ZELQORA doesn’t guess: it skips those namespaces and says how many.',
  },
  {
    id: 'lower-requests-from-costs',
    category: 'finops',
    question: 'Can ZELQORA lower what an app asks for?',
    tags: ['requests', 'cpu', 'memory', 'rightsizing', 'savings', 'cost', 'autoscaler', 'undo'],
    answer: 'Yes, once somebody approves it. The **Costs** page names the apps that ask for more than twice the most they used:',
    bulletPoints: [
      '**Measured first:** for at least 24 hours, by the agent (1.29.0 or later). What an app does less often, such as once a week, isn’t in the numbers, so the page says how long it was measured.',
      '**What changes:** the app’s pods are replaced by ones that ask for half as much again as the most they used. Limits stay as they are.',
      '**If it isn’t enough:** when the new pods don’t become ready, the app gets its old request back.',
      '**Left out, with the reason:** apps whose autoscaler counts copies in percent of the request, and apps whose requests another program sets.',
      '**The saving** is an estimate. The bill gets lower once the cluster needs fewer or smaller nodes.',
    ],
    tip: 'Deleting an unused volume stays a step for you, because it deletes the data.',
  },
  {
    id: 'executive-sla-reporting',
    category: 'finops',
    question: 'How is the incident-free time in reports computed?',
    tags: ['sla', 'uptime', 'incident-free', 'executive', 'report', 'mttr'],
    answer:
      'Incident-free time is the share of the last 30 days (or the time since a cluster was added, if shorter) during which the cluster had no open pod incident. Overlapping incidents are counted once, and incidents without a recorded resolve time are reported separately instead of guessed. It measures pod incidents only and is not an SLA. MTTR averages only incidents with both a start and a resolve time; with none, reports show N/A.',
  },

  // AI
  {
    id: 'ai-copilot-model',
    category: 'ai-copilot',
    question: 'Which AI models does ZELQORA use?',
    tags: ['claude', 'anthropic', 'openai', 'azure', 'groq', 'ollama', 'llm', 'copilot', 'models', 'api key'],
    answer:
      'The one your organization chooses, with your own API key (**Settings**, **AI and data sources**): **Claude** (Anthropic), **OpenAI**, **Azure OpenAI**, **Groq**, your own **Ollama** server, or any OpenAI-compatible service such as Mistral, DeepSeek or OpenRouter. The provider bills your key for the usage. Without a key, or when the provider fails, ZELQORA answers with its built-in rules, which need no external service.',
    tip: 'The ZELQORA server calls the model, so an Ollama server needs a public https address, unless whoever runs your ZELQORA server allows a local one.',
  },
  {
    id: 'ai-role',
    category: 'ai-copilot',
    question: 'What is the AI allowed to do?',
    tags: ['ai', 'investigation', 'hallucination', 'lookups', 'autonomous', 'diagnosis', 'tools'],
    answer: 'It explains. It never chooses or runs a fix:',
    bulletPoints: [
      '**Diagnosis:** it names the likely cause of a failure. The fix comes from ZELQORA’s own rules and follows your approval rules.',
      '**Look things up before diagnosing** (off by default, in the same place): it may first look at recent changes, other pods, nodes, past incidents, and your logs and metrics when Loki or Prometheus is connected. These lookups are read-only, limited to that cluster, at most 5 per diagnosis, and listed on the issue.',
      '**Copilot:** it answers questions about your clusters, and on an incident’s page about that incident. AI answers can be wrong, so check a command before you run it.',
    ],
  },
  {
    id: 'ai-privacy-and-logs',
    category: 'ai-copilot',
    question: 'What is sent to the AI provider?',
    tags: ['ai', 'copilot', 'privacy', 'telemetry', 'rca', 'llm', 'logs', 'loki', 'prometheus', 'redaction'],
    answer: 'Nothing, until your organization connects one. After that, only the provider you chose receives:',
    bulletPoints: [
      '**For a diagnosis:** the failing pod’s name, namespace, status and error, its latest events, and its last log lines.',
      '**With Prometheus or Loki connected:** the pod’s CPU, memory and restart numbers, and its recent log lines from Loki.',
      '**In the copilot’s window:** what you type, your clusters’ names and status, and the names of failing pods.',
      '**When you ask the copilot on an incident’s page:** all of that, and what the page shows: the error, the latest events and last log lines, what changed, the timeline and the fixes so far.',
    ],
    tip: 'ZELQORA masks passwords, tokens and keys in common forms before a diagnosis or an incident is sent, whichever agent version you run. You don’t need an AI provider: finding failures, explaining them with the built-in rules and fixing them all work without one.',
  },
];
