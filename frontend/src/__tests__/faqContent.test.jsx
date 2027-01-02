/* global process */
// The Help page says what the app does today. These tests compare its numbers with the code they describe, so
// a change there fails here until the answer is updated.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { CRITICAL_PODS } from '../utils/attention';
import { problemWords } from '../utils/problemWords';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, within } from '@testing-library/react';

vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));

import FaqPage from '../pages/FaqPage';
import { INCIDENT_DAYS, METRICS_DAYS } from '../components/OldDataCard';
import { FAQ_CATEGORIES, FAQ_DATA } from '../pages/faqContent';
import { NAV_ITEMS } from '../navigation';

const repoFile = (path) => readFileSync(resolve(process.cwd(), '..', path), 'utf8');
const entry = (id) => FAQ_DATA.find((faq) => faq.id === id);
const text = (id) => {
  const { answer, bulletPoints = [], tip = '', steps = [] } = entry(id);
  return [answer, ...bulletPoints, tip, ...steps.map((s) => `${s.title}\n${s.code}`)].join('\n');
};
const number = (source, pattern) => Number(source.match(pattern)[1]);

describe('FAQ answers match the code', () => {
  it('plan limits', () => {
    const plans = repoFile('backend/app/services/plans.py');
    for (const [, name, clusters, nodes, users] of plans.matchAll(
      /Plan\("\w+", "(\w+)", max_clusters=(\w+), max_nodes=(\w+), max_users=(\w+)\)/g,
    )) {
      const expected = clusters === 'None'
        ? `**${name}:** no limits.`
        : `**${name}:** ${clusters} cluster${clusters === '1' ? '' : 's'}, ${nodes} nodes, ${users} users.`;
      expect(entry('plan-limits').bulletPoints).toContain(expected);
    }
    expect(entry('plan-limits').bulletPoints).toHaveLength([...plans.matchAll(/^\s+Plan\("/gm)].length);
  });

  it('when a silent cluster turns amber and offline', () => {
    const poller = repoFile('backend/app/services/poller.py');
    const amber = number(poller, /if age_sec > (\d+):/);
    const offline = number(poller, /"Warning" if age_sec < (\d+) else "Offline"/);
    expect(text('agent-disconnect-sentinel')).toContain(`After ${amber} seconds`);
    expect(text('agent-disconnect-sentinel')).toContain(`from ${offline} seconds`);
    expect(text('health-colors')).toContain(`more than ${amber} seconds`);
    expect(text('health-colors')).toContain(`for ${offline} seconds`);
  });

  it('how many failures make a cluster critical', () => {
    const limit = number(repoFile('backend/app/agent/push_agent.py'), /"Critical" if len\(issues\) > (\d+)/);
    expect(text('health-colors')).toContain(`1 to ${limit} failures`);
    expect(text('health-colors')).toContain(`${limit + 1} or more failures`);
    // These two make it critical by themselves, on the server and here.
    const critical = /CRITICAL_STATUSES = \((.*)\)/.exec(repoFile('backend/app/services/cluster_overview.py'))[1].match(/\w+/g);
    expect(critical).toEqual(CRITICAL_PODS);
    expect(critical.map((status) => problemWords(status).title)).toEqual(['Keeps crashing', 'Ran out of memory']);
    expect(text('health-colors')).toContain('keeps crashing or ran out of memory');
  });

  it('how often the agent reports, and how much of a log it sends', () => {
    const agent = repoFile('backend/app/agent/push_agent.py');
    const chart = repoFile('charts/zelqora-agent/values.yaml');
    expect(text('outbound-vs-inbound')).toContain(`every ${number(chart, /pollInterval: "(\d+)"/)} seconds`);
    expect(text('outbound-vs-inbound')).toContain(`every ${number(agent, /"SCAN_INTERVAL", "(\d+)"/)} as a script`);
    expect(text('secrets-and-pii')).toContain(`up to ${number(agent, /def fetch_pod_logs\(.*lines: int = (\d+)/)} lines`);
  });

  it('how long a problem waits before it counts', () => {
    const agent = repoFile('backend/app/agent/push_agent.py');
    const chart = repoFile('charts/zelqora-agent/values.yaml');
    const minutes = (name) => number(agent, new RegExp(`^${name} = (\\d+)`, 'm')) / 60;
    expect(minutes('STUCK_STARTING_SECONDS')).toBe(minutes('PENDING_GRACE_SECONDS'));
    expect(text('first-report')).toContain(`can’t start counts after ${minutes('PENDING_GRACE_SECONDS')} minutes, or after ${minutes('SLOW_STARTING_SECONDS')}`);
    expect(text('first-report')).toContain(`isn’t ready counts after ${minutes('UNREADY_AFTER_SECONDS')} minutes`);
    expect(text('first-report')).toContain(`ready before counts after ${minutes('LOST_READY_SECONDS')}`);
    expect(text('first-report')).toContain(`hasn’t finished counts after ${minutes('INIT_AFTER_SECONDS')}.`);
    expect(text('first-report')).toContain(`no ready pod counts after ${minutes('SERVICE_AFTER_SECONDS')}, and so does an Ingress or route`);
    expect(text('first-report')).toContain(`every ${number(chart, /pollInterval: "(\d+)"/)} seconds with Helm, every ${number(agent, /"SCAN_INTERVAL", "(\d+)"/)} as a script`);
    expect(text('first-report')).toContain(`from ${number(agent, /^CERTIFICATE_EXPIRES_DAYS = (\d+)/m)} days before it expires`);
    // The same numbers in the app.
    const waits = `can’t start after ${minutes('PENDING_GRACE_SECONDS')} minutes, a new one that isn’t ready after ${minutes('UNREADY_AFTER_SECONDS')}`;
    expect(repoFile('frontend/src/components/cluster-detail/ClusterIssuesTab.tsx')).toContain(waits);
    expect(repoFile('frontend/src/components/AddClusterModal.tsx')).toContain(waits.replace('start after', 'start counts after'));
  });

  it('the agent has no permission to read Secrets', () => {
    const rbac = repoFile('charts/zelqora-agent/templates/rbac.yaml') + repoFile('charts/zelqora-agent/templates/_helpers.tpl');
    const resources = [...rbac.matchAll(/resources: \[(.*)\]/g)].map((m) => m[1]).join(',');
    expect(resources).toContain('"pods"');
    expect(resources).not.toMatch(/"(secrets|\*)"/);
    expect(text('outbound-vs-inbound')).toContain('checkAddressCertificates=false');
    expect(repoFile('charts/zelqora-agent/values.yaml')).toMatch(/^checkAddressCertificates: true/m);
  });

  it('fix limits, expiry, runbook steps, signatures, history and passwords', () => {
    const policy = repoFile('backend/app/services/remediation_policy.py');
    expect(text('approvals')).toContain(`(${number(policy, /"max_actions_per_hour": (\d+)/)} by default)`);
    expect(text('approvals')).toContain(`within ${number(repoFile('backend/app/services/stale_fixes.py'), /^APPROVAL_EXPIRY_HOURS = (\d+)/m)} hours`);
    expect(number(policy, /^MAX_MEMORY_RAISES_PER_DAY = (\d+)/m)).toBe(2);
    expect(text('self-healing-tailored-scenarios')).toContain('twice in 24 hours');
    expect(text('runbooks')).toContain(`up to ${number(repoFile('backend/app/services/runbooks.py'), /^MAX_STEPS = (\d+)/m)} steps`);
    expect(text('signed-fixes')).toContain(`after ${number(repoFile('backend/app/core/action_signing.py'), /^DEFAULT_TTL_SECONDS = (\d+)/m) / 60} minutes`);
    const retention = repoFile('backend/app/services/metrics_trend.py');
    expect(METRICS_DAYS).toBe(number(retention, /^METRICS_RETENTION_DAYS = (\d+)/m));
    expect(INCIDENT_DAYS).toBe(number(retention, /^INCIDENT_RETENTION_DAYS = (\d+)/m));
    expect(text('data-protection')).toContain(`CPU and memory history after ${METRICS_DAYS} days`);
    expect(text('data-protection')).toContain(`finished fixes after ${INCIDENT_DAYS} days`);
    expect(text('incident-history')).toContain(`deleted after ${INCIDENT_DAYS} days`);
    expect(text('password-help')).toContain(`at least ${number(repoFile('backend/app/core/password_policy.py'), /^MIN_PASSWORD_LENGTH = (\d+)/m)} characters`);
    expect(text('ai-role')).toContain(`at most ${number(repoFile('backend/app/services/ai_investigation.py'), /^MAX_LOOKUPS = (\d+)/m)} per diagnosis`);
  });

  it('install commands that allow fixes carry the signing key, which the chart requires', () => {
    const commands = FAQ_DATA.flatMap((faq) => faq.steps || []).map((step) => step.code);
    const withFixes = commands.filter((code) => code.includes('rbac.profile=remediation'));
    expect(withFixes).not.toHaveLength(0);
    for (const code of withFixes) expect(code).toContain('actionSigningPublicKey=');
  });

  it('pages it sends people to exist', () => {
    const titles = NAV_ITEMS.map((item) => item.title);
    const mentioned = [...JSON.stringify(FAQ_DATA).matchAll(/\*\*([^*]+)\*\* page/g)].map((m) => m[1]);
    expect(mentioned.length).toBeGreaterThan(5);
    expect(titles).toEqual(expect.arrayContaining(mentioned));
  });

  it('pages, buttons and tabs that it and the setup guide name are called that in the app', () => {
    // The words after "click", "open", "under" and the like name something on the screen.
    const texts = [...FAQ_DATA.flatMap(({ answer, bulletPoints = [], tip = '' }) => [answer, ...bulletPoints, tip])].join('\n');
    const named = [...texts.matchAll(/(?:[Cc]lick|[Cc]hoose|[Oo]pen|[Pp]ress|[Uu]nder|[Tt]hen|[Tt]he|[Ww]ith|[Oo]r|button|,) \*\*([^*]+)\*\*/g)].map((m) => m[1])
      .filter((name) => /^[A-Z][^+]{2,}$/.test(name) && !name.endsWith(':'));
    const sources = Object.entries(import.meta.glob('../**/*.{ts,tsx}', { query: '?raw', import: 'default', eager: true }));
    const [, guideSource] = sources.find(([path]) => path.endsWith('/DocsModal.tsx'));
    const guide = [...guideSource.matchAll(/<strong>([^<]+ → [^<]+)<\/strong>/g)].flatMap((m) => m[1].split(' → '));
    expect(named.length).toBeGreaterThan(25);
    expect(guide).toEqual(['Clusters', 'Connect a cluster', 'Agent', 'Connect a cluster', 'Demo cluster']);
    const app = sources.filter(([path]) => !/__tests__|faqContent|DocsModal|\.test\./.test(path)).map(([, source]) => source).join('\n');
    const onScreen = (name) => ['>', '> ', "'", '"', '/> '].some((start) => app.includes(start + name)) || new RegExp(`^\\s+${name.replace(/[?]/g, '\\?')}\\s*$`, 'm').test(app);
    expect([...new Set([...named, ...guide])].filter((name) => !onScreen(name))).toEqual([]);
  });
});

describe('FaqPage', () => {
  it('has a filter with the right count for every category', () => {
    render(<FaqPage />);
    for (const [id, label] of Object.entries(FAQ_CATEGORIES)) {
      const count = FAQ_DATA.filter((faq) => faq.category === id).length;
      expect(count).toBeGreaterThan(0);
      const filter = screen.getByRole('button', { name: `${label} ${count}` });
      expect(filter).toHaveAttribute('aria-pressed', 'false');
      fireEvent.click(filter);
      expect(filter).toHaveAttribute('aria-pressed', 'true');
      expect(screen.getByRole('status')).toHaveTextContent(`${count} question`);
      expect(document.querySelectorAll('.zq-faq-card')).toHaveLength(count);
    }
    expect(new Set(FAQ_DATA.map((faq) => faq.id)).size).toBe(FAQ_DATA.length);
  });

  it('says what each guide is, and offers only the ones there are', () => {
    const onOpenDocs = vi.fn();
    const { rerender } = render(<FaqPage onOpenDocs={onOpenDocs} onOpenTour={vi.fn()} />); // a phone: no list of keys
    const guides = within(screen.getByRole('region', { name: 'Guides' })).getAllByRole('listitem');
    expect(guides.map((guide) => within(guide).getByRole('button').textContent)).toEqual(['Setup guide', 'Product tour']);
    for (const guide of guides) expect(guide.textContent.length).toBeGreaterThan(40);
    fireEvent.click(screen.getByRole('button', { name: 'Setup guide' }));
    expect(onOpenDocs).toHaveBeenCalledOnce();
    rerender(<FaqPage />);
    expect(screen.queryByRole('region', { name: 'Guides' })).toBeNull();
  });

  it('shows bold and code as such, never the marks, in every answer', () => {
    render(<FaqPage />);
    for (const faq of FAQ_DATA) {
      const card = document.getElementById(`faq-card-${faq.id}`);
      const header = within(card).getAllByRole('button')[0];
      if (header.getAttribute('aria-expanded') === 'false') fireEvent.click(header);
      const answer = document.getElementById(`faq-answer-${faq.id}`).cloneNode(true);
      answer.querySelectorAll('pre').forEach((pre) => pre.remove());
      expect(answer.textContent).not.toMatch(/\*\*|`/);
    }
  });

  it('finds a question by words in its details', () => {
    render(<FaqPage />);
    fireEvent.change(screen.getByRole('combobox', { name: 'Search the FAQ' }), { target: { value: 'CoreDNS' } });
    expect(document.getElementById('faq-card-rce-and-security')).toBeInTheDocument();
    expect(document.getElementById('faq-card-plan-limits')).toBeNull();
  });
});
