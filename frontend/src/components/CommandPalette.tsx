import { useEffect, useMemo, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';
import { BookOpen, Bot, HelpCircle, Keyboard, LogIn, LogOut, Plus, Search, Server, Shield, Terminal, X } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import Modal from './Modal';
import { isOffered, NAV_MENU } from '../navigation';
import { clusterState } from '../utils/clusterState';
import type { ClusterHealth } from '../utils/clusterHealth';
import { findMatches } from '../utils/commandSearch';
import { soundFx } from '../utils/audioFx';
import { hasRole } from '../utils/roles';
import type { DialogName } from '../hooks/useDialogs';
import type { FleetCluster } from '../hooks/useClusters';
import type { TabId, UserResponse } from '../types/api';

interface Command {
  id: string;
  label: string;
  keywords?: string;
  detail?: string;
  state?: { health: ClusterHealth; label: string };
  icon: LucideIcon;
  run: () => void;
}

interface CommandGroup {
  name: string;
  commands: Command[];
}

export interface CommandPaletteProps {
  user: Pick<UserResponse, 'role' | 'can_invite_organizations'> | null;
  clusters: FleetCluster[];
  onClose: () => void;
  onOpenPage: (page: TabId) => void;
  onOpenCluster: (cluster: FleetCluster) => void;
  /** Opens a page with the text in the header's search box. */
  onSearchPage: (page: TabId, text: string) => void;
  onOpenDialog: (name: DialogName) => void;
  onOpenCopilot: () => void;
  onSignOut: () => void;
}

const URGENCY: ClusterHealth[] = ['critical', 'offline', 'warning', 'healthy'];
/** The pages the header's search box filters. */
const SEARCHABLE_PAGES: [TabId, string][] = [['incidents', 'incidents'], ['pods', 'failures'], ['clusters', 'clusters']];
const MAX_ATTENTION = 5;
const MAX_CLUSTERS = 8;

const optionId = (command: Command) => `command-${command.id}`;

/**
 * Ctrl+K: go to any page or cluster, or start something, by typing a part of its name. It offers what the person's
 * role allows, and never changes a cluster itself: it opens the cluster, where a fix asks and waits for approval as
 * always.
 */
export default function CommandPalette({
  user, clusters, onClose, onOpenPage, onOpenCluster, onSearchPage, onOpenDialog, onOpenCopilot, onSignOut,
}: CommandPaletteProps) {
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const text = query.trim();

  // After the dialog's own effect, which puts the focus on the dialog.
  useEffect(() => inputRef.current?.focus(), []);

  const groups = useMemo((): CommandGroup[] => {
    const pages: Command[] = NAV_MENU.flatMap((entry) => entry.pages.filter((item) => isOffered(item, user)).map((item) => ({
      id: `page-${item.id}`,
      label: item.title,
      keywords: item.keywords,
      detail: entry.title === item.title ? undefined : entry.title,
      icon: item.icon,
      run: () => onOpenPage(item.id as TabId),
    })));
    const fleet: Command[] = clusters.map((cluster) => {
      const state = clusterState(cluster);
      return {
        id: `cluster-${cluster.cluster_id || cluster.id}`,
        label: cluster.name,
        keywords: `${cluster.provider || ''} ${state.label} ${cluster.cluster_id || cluster.id || ''}`,
        detail: cluster.provider || undefined,
        state,
        icon: Server,
        run: () => onOpenCluster(cluster),
      };
    });
    const actions: Command[] = [
      ...(hasRole(user, 'operator')
        ? [{ id: 'connect', label: 'Connect a cluster', keywords: 'add new agent install', icon: Plus, run: () => onOpenDialog('addCluster') }] : []),
      ...(user ? [{ id: 'copilot', label: 'Ask the copilot', keywords: 'ai chat question', icon: Bot, run: onOpenCopilot }] : []),
      ...(hasRole(user, 'admin') ? [{ id: 'terminal', label: 'Open the terminal', keywords: 'kubectl console shell command', icon: Terminal, run: () => onOpenDialog('terminal') }] : []),
      ...(user ? [{ id: 'security', label: 'Show the security checks', keywords: 'trivy vulnerabilities score audit', icon: Shield, run: () => onOpenDialog('security') }] : []),
      { id: 'docs', label: 'Open the setup guide', keywords: 'docs help helm install manual', icon: BookOpen, run: () => onOpenDialog('docs') },
      { id: 'tour', label: 'Show the product tour', keywords: 'welcome introduction help', icon: HelpCircle, run: () => onOpenDialog('tour') },
      { id: 'shortcuts', label: 'Show the keyboard shortcuts', keywords: 'keys hotkeys help', icon: Keyboard, run: () => onOpenDialog('shortcuts') },
      user
        ? { id: 'sign-out', label: 'Sign out', keywords: 'log out logout', icon: LogOut, run: onSignOut }
        : { id: 'sign-in', label: 'Sign in', keywords: 'log in login account', icon: LogIn, run: () => onOpenDialog('auth') },
    ];

    if (!text) {
      const attention = fleet
        .map((command) => ({ command, health: command.state!.health }))
        .filter(({ health }) => health !== 'healthy')
        .sort((a, b) => URGENCY.indexOf(a.health) - URGENCY.indexOf(b.health))
        .map(({ command }) => command);
      return [
        { name: shortened('Clusters that need attention', attention.length, MAX_ATTENTION), commands: attention.slice(0, MAX_ATTENTION) },
        { name: 'Actions', commands: actions },
        { name: 'Pages', commands: pages },
      ].filter((group) => group.commands.length > 0);
    }

    // The kind of entry with the best match comes first, so Enter opens it.
    const found = [
      { name: 'Pages', matches: findMatches(pages, text), limit: pages.length },
      { name: 'Clusters', matches: findMatches(fleet, text), limit: MAX_CLUSTERS },
      { name: 'Actions', matches: findMatches(actions, text), limit: actions.length },
    ]
      .filter(({ matches }) => matches.length > 0)
      .sort((a, b) => a.matches[0].rank - b.matches[0].rank)
      .map(({ name, matches, limit }) => ({
        name: shortened(name, matches.length, limit),
        commands: matches.slice(0, limit).map(({ entry }) => entry),
      }));
    const search: Command[] = SEARCHABLE_PAGES.map(([page, what]) => ({
      id: `search-${page}`, label: `Search the ${what} for “${text}”`, icon: Search, run: () => onSearchPage(page, text),
    }));
    return [...found, { name: 'Search', commands: search }];
  }, [clusters, onOpenCluster, onOpenCopilot, onOpenDialog, onOpenPage, onSearchPage, onSignOut, text, user]);

  const commands = groups.flatMap((group) => group.commands);
  // The fleet can change while the list is open.
  const activeIndex = Math.min(active, commands.length - 1);
  const activeCommand = commands[activeIndex];
  const found = text ? commands.length - SEARCHABLE_PAGES.length : commands.length;

  const activeId = optionId(activeCommand);
  useEffect(() => {
    document.getElementById(activeId)?.scrollIntoView?.({ block: 'nearest' });
  }, [activeId]);

  const choose = (command: Command) => {
    soundFx.playClick();
    onClose();
    command.run();
  };

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.nativeEvent.isComposing) return; // Enter and the arrows belong to the input method, for example for Japanese
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const step = e.key === 'ArrowDown' ? 1 : -1;
      setActive((activeIndex + step + commands.length) % commands.length);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      choose(activeCommand);
    }
  };

  return (
    <Modal
      onClose={onClose}
      ariaLabel="Go to a page or cluster"
      overlayClassName="modal-overlay zq-palette-overlay"
      contentClassName="zq-palette"
      showCloseButton={false}
    >
      <div className="zq-palette-search">
        <Search size={18} aria-hidden="true" />
        <input
          ref={inputRef}
          type="text"
          role="combobox"
          aria-label="Page, cluster or action"
          aria-expanded="true"
          aria-controls="command-list"
          aria-activedescendant={activeId}
          aria-autocomplete="list"
          autoComplete="off"
          spellCheck={false}
          placeholder="Type a page, a cluster or an action"
          value={query}
          onChange={(e) => { setQuery(e.target.value); setActive(0); }}
          onKeyDown={onKeyDown}
        />
        <button type="button" className="close-btn" aria-label="Close" onClick={onClose}><X size={18} aria-hidden="true" /></button>
      </div>

      <p className="zq-visually-hidden" role="status">
        {text && (found > 0 ? `${found} found` : 'No page, cluster or action has this name. You can search for it.')}
      </p>
      {text && found === 0 && <p className="zq-palette-none" aria-hidden="true">No page, cluster or action has this name.</p>}

      <div id="command-list" className="zq-palette-list" role="listbox" aria-label="Results">
        {groups.map((group, at) => (
          <div key={group.name} role="group" aria-labelledby={`command-group-${at}`}>
            <div id={`command-group-${at}`} className="zq-palette-group" role="presentation">{group.name}</div>
            {group.commands.map((command) => {
              const Icon = command.icon;
              const index = commands.indexOf(command);
              return (
                // The keyboard stays in the text field, which moves the selection and opens it.
                <div
                  key={command.id}
                  id={optionId(command)}
                  role="option"
                  aria-selected={index === activeIndex}
                  className="zq-palette-option"
                  onMouseMove={() => { if (index !== activeIndex) setActive(index); }}
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => choose(command)}
                >
                  <Icon size={16} aria-hidden="true" />
                  <span className="zq-palette-label">{command.label}</span>
                  {command.detail && <span className="zq-palette-detail">{command.detail}</span>}
                  {command.state && <span className={`badge badge-${command.state.health}`}>{command.state.label}</span>}
                </div>
              );
            })}
          </div>
        ))}
      </div>

      <div className="zq-palette-keys" aria-hidden="true">
        <span><kbd>↑</kbd> <kbd>↓</kbd> choose</span>
        <span><kbd>Enter</kbd> open</span>
        <span><kbd>Esc</kbd> close</span>
      </div>
    </Modal>
  );
}

/** Says when a group shows only its first entries. */
function shortened(name: string, total: number, limit: number): string {
  return total > limit ? `${name} (first ${limit} of ${total})` : name;
}
