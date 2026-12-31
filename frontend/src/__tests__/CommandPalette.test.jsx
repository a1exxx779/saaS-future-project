// UI item 5: Ctrl+K goes to any page or cluster and starts the actions the person's role allows.
import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import CommandPalette from '../components/CommandPalette';
import { NAV_ITEMS } from '../navigation';
import { findMatches, matchRank } from '../utils/commandSearch';

const cluster = (name, overall_status = 'Healthy', more = {}) => ({
  cluster_id: `id-${name}`, name, provider: 'AWS EKS', overall_status, total_nodes: 1, ready_nodes: 1, last_checked_at: '2026-12-30 08:00:00 UTC', ...more,
});
const show = (props = {}) => {
  const on = Object.fromEntries(['onClose', 'onOpenPage', 'onOpenCluster', 'onSearchPage', 'onOpenDialog', 'onOpenCopilot', 'onSignOut'].map((name) => [name, vi.fn()]));
  const all = { user: { role: 'Admin' }, clusters: [], ...on, ...props };
  const view = render(<CommandPalette {...all} />);
  return { ...on, update: (next) => view.rerender(<CommandPalette {...all} {...next} />) };
};
const field = () => screen.getByRole('combobox');
const type = (value) => fireEvent.change(field(), { target: { value } });
const press = (key) => fireEvent.keyDown(field(), { key });
const options = () => screen.getAllByRole('option').map((option) => option.querySelector('.zq-palette-label').textContent);
const selected = () => screen.getByRole('option', { selected: true }).querySelector('.zq-palette-label').textContent;

describe('matching', () => {
  it('ranks the name before other words, and a beginning before a middle', () => {
    expect(matchRank({ label: 'Pods' }, 'PODS ')).toBe(0);
    expect(matchRank({ label: 'Pods' }, 'po')).toBe(1);
    expect(matchRank({ label: 'prod-eu-west' }, 'west prod')).toBe(2);
    expect(matchRank({ label: 'prod-eu' }, 'rod')).toBe(3);
    expect(matchRank({ label: 'Organization', keywords: 'invite' }, 'inv')).toBe(4);
    expect(matchRank({ label: 'Settings', keywords: 'two-factor' }, 'actor')).toBe(5);
    expect(matchRank({ label: 'prod-eu' }, 'prod us')).toBeNull();
  });

  it('keeps the order of equally good entries', () => {
    const entries = ['staging-b', 'staging-a', 'my staging'].map((label) => ({ label }));
    expect(findMatches(entries, 'staging').map(({ entry }) => entry.label)).toEqual(['staging-b', 'staging-a', 'my staging']);
  });
});

describe('CommandPalette', () => {
  it('starts with the clusters that need attention, worst first, then actions and every page', () => {
    show({ clusters: [cluster('fine'), cluster('slow', 'Warning'), cluster('gone', 'Offline'), cluster('broken', 'Critical')] });
    expect(field()).toHaveFocus();
    expect(options().slice(0, 3)).toEqual(['broken', 'gone', 'slow']);
    expect(options()).not.toContain('fine');
    expect(within(screen.getByRole('group', { name: 'Pages' })).getAllByRole('option')).toHaveLength(NAV_ITEMS.filter((item) => item.needs !== 'server').length);
  });

  it('never calls a cluster healthy that has not reported yet', () => {
    show({ clusters: [cluster('fine'), cluster('new', 'Healthy', { total_nodes: 0, ready_nodes: 0, last_checked_at: 'Waiting for the first report' })] });
    expect(within(screen.getByRole('group', { name: 'Clusters that need attention' })).getByRole('option')).toHaveTextContent('newAWS EKSNo report yet');
    type('healthy');
    expect(options()).toContain('fine');
    expect(options()).not.toContain('new');
  });

  it('says under which menu entry a page is, when the page has another name', () => {
    show();
    const pages = within(screen.getByRole('group', { name: 'Pages' })).getAllByRole('option').map((option) => option.textContent);
    expect(pages).toEqual(expect.arrayContaining(['Incidents', 'Clusters', 'NodesClusters', 'Audit LogChanges', 'AlertsSettings', 'Help']));
  });

  it('finds the pages by the words the menu used before', () => {
    show();
    for (const [words, page] of [['faq', 'Help'], ['security questions', 'Help'], ['changes', 'GitOps Drift'], ['money', 'Costs'], ['idle', 'Costs'], ['recovery', 'Reports']]) {
      type(words);
      expect(selected()).toBe(page);
    }
  });

  it('opens a page found by another word for it', () => {
    const { onOpenPage, onClose } = show();
    type('two-factor');
    expect(selected()).toBe('Your account');
    press('Enter');
    expect(onOpenPage).toHaveBeenCalledWith('settings');
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('puts the kind with the best match first, and opens a cluster with its state shown', () => {
    const prod = cluster('prod-eu', 'Critical');
    const { onOpenCluster } = show({ clusters: [cluster('audit-logs-prod'), prod] });
    type('prod-eu');
    expect(screen.getByRole('option', { selected: true })).toHaveTextContent('prod-euAWS EKSCritical');
    press('Enter');
    expect(onOpenCluster).toHaveBeenCalledWith(prod);
  });

  it('finds clusters by state and provider, and says when it shows only the first', () => {
    show({ clusters: Array.from({ length: 12 }, (_, i) => cluster(`c${i}`, i < 10 ? 'Critical' : 'Healthy', { provider: i < 10 ? 'AWS EKS' : 'Azure AKS' })) });
    type('critical');
    expect(within(screen.getByRole('group', { name: 'Clusters (first 8 of 10)' })).getAllByRole('option')).toHaveLength(8);
    type('azure');
    expect(within(screen.getByRole('group', { name: 'Clusters' })).getAllByRole('option')).toHaveLength(2);
  });

  it('moves with the arrow keys, around the ends too, and names the chosen entry to screen readers', () => {
    show();
    const all = options();
    expect(selected()).toBe(all[0]);
    press('ArrowDown');
    expect(selected()).toBe(all[1]);
    press('ArrowUp');
    press('ArrowUp');
    expect(selected()).toBe(all.at(-1));
    expect(field()).toHaveAttribute('aria-activedescendant', screen.getByRole('option', { selected: true }).id);
    type('pods');
    expect(selected()).toBe('Pods'); // typing starts at the best match again
  });

  it('offers a search when nothing has the name, and says so', () => {
    const { onSearchPage } = show();
    type('checkout-6d9f');
    expect(screen.getByRole('status')).toHaveTextContent('No page, cluster or action has this name.');
    expect(options()).toEqual(['incidents', 'failures', 'clusters'].map((what) => `Search the ${what} for “checkout-6d9f”`));
    press('ArrowDown');
    press('Enter');
    expect(onSearchPage).toHaveBeenCalledWith('pods', 'checkout-6d9f');
  });

  it.each([
    ['Admin', ['Connect a cluster', 'Ask the copilot', 'Open the terminal', 'Show the security checks', 'Open the setup guide', 'Show the product tour', 'Show the keyboard shortcuts', 'Sign out']],
    ['operator', ['Connect a cluster', 'Ask the copilot', 'Show the security checks', 'Open the setup guide', 'Show the product tour', 'Show the keyboard shortcuts', 'Sign out']],
    ['viewer', ['Ask the copilot', 'Show the security checks', 'Open the setup guide', 'Show the product tour', 'Show the keyboard shortcuts', 'Sign out']],
    [null, ['Open the setup guide', 'Show the product tour', 'Show the keyboard shortcuts', 'Sign in']],
  ])('offers the actions that %s may do', (role, expected) => {
    show({ user: role && { role } });
    const actions = within(screen.getByRole('group', { name: 'Actions' })).getAllByRole('option');
    expect(actions.map((option) => option.textContent)).toEqual(expected);
  });

  it('starts an action', () => {
    const { onOpenDialog, onOpenCopilot } = show();
    fireEvent.click(screen.getByRole('option', { name: 'Open the terminal' }));
    expect(onOpenDialog).toHaveBeenCalledWith('terminal');
    fireEvent.click(screen.getByRole('option', { name: 'Ask the copilot' }));
    expect(onOpenCopilot).toHaveBeenCalled();
  });

  it('still has an entry chosen when the fleet shrinks while it is open', () => {
    const { update } = show({ clusters: [cluster('a', 'Critical'), cluster('b', 'Critical')] });
    press('ArrowUp');
    update({ clusters: [] });
    expect(selected()).toBe('Help');
  });

  it('leaves Enter to an input method that is composing a word', () => {
    const { onClose } = show();
    fireEvent.keyDown(field(), { key: 'Enter', isComposing: true });
    expect(onClose).not.toHaveBeenCalled();
  });
});
