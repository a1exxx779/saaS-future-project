// UX item 7, part A: keys to move through a list and to the main pages, a list of them, and a link that skips the menu.
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { act, createEvent, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';

vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));

import App from '../App';
import Modal from '../components/Modal';
import ShortcutsModal from '../components/ShortcutsModal';
import { useShortcuts } from '../hooks/useShortcuts';
import { NAV_ITEMS } from '../navigation';
import { FAQ_DATA } from '../pages/faqContent';
import { moveToRow, setSingleKeys, singleKeysOn } from '../utils/singleKeys';

const WITH_KEY = NAV_ITEMS.filter((item) => item.goKey);
let goTo;
let dialogs;
let opened;
function Keys({ active = true, admin = false }) {
  useShortcuts({ active, admin, dialogs, goTo });
  return null;
}
const press = (key, extra = {}, target = document.activeElement || document.body) => {
  const event = createEvent.keyDown(target, { key, ...extra });
  fireEvent(target, event);
  return event;
};

beforeEach(() => {
  localStorage.clear();
  goTo = vi.fn();
  opened = new Set();
  dialogs = { isOpen: (name) => opened.has(name), open: vi.fn((name) => opened.add(name)), close: vi.fn((name) => opened.delete(name)) };
});
afterEach(() => vi.useRealTimers());

const list = (
  <main tabIndex={-1}>
    <button type="button">Above</button>
    <table><tbody>
      {['one', 'two', 'three'].map((name) => <tr key={name}><td><a href={`#${name}`} data-row>{name}</a></td><td><button type="button">Fix {name}</button></td></tr>)}
      <tr><td>no way to open this one</td></tr>
    </tbody></table>
    <div hidden><ul><li><a href="#hidden" data-row>hidden</a></li></ul></div>
    <ul><li><button type="button" data-row>four</button></li></ul>
  </main>
);

describe('J and K', () => {
  it('move the focus row by row, over several lists, and stop at the ends', () => {
    render(<>{list}<Keys /></>);
    const seen = ['j', 'j', 'j', 'j', 'j', 'k', 'k', 'k', 'k', 'k'].map((key) => {
      expect(press(key).defaultPrevented).toBe(true);
      return document.activeElement.textContent;
    });
    expect(seen).toEqual(['one', 'two', 'three', 'four', 'four', 'three', 'two', 'one', 'one', 'one']);
  });

  it('start from the row somebody is in, also with Caps Lock', () => {
    render(<>{list}<Keys /></>);
    screen.getByRole('button', { name: 'Fix two' }).focus();
    press('J');
    expect(screen.getByText('three')).toHaveFocus();
    screen.getByRole('button', { name: 'Above' }).focus();
    press('j');
    expect(screen.getByText('one')).toHaveFocus();
  });

  it('go on after the row that was open, once nothing has the focus', () => {
    render(<>{list}<Keys /></>);
    press('j');
    press('j');
    act(() => document.activeElement.blur());
    press('j');
    expect(screen.getByText('three')).toHaveFocus();
  });

  it('are left to the browser on a page without rows', () => {
    render(<><main><p>Nothing to list</p></main><Keys /></>);
    expect(moveToRow(1)).toBe(false);
    expect(press('j').defaultPrevented).toBe(false);
  });
});

describe('G and a letter', () => {
  it.each(WITH_KEY.map((item) => [item.goKey, item.id]))('g %s opens %s', (key, id) => {
    render(<Keys />);
    press('g');
    expect(press(key).defaultPrevented).toBe(true);
    expect(goTo).toHaveBeenCalledExactlyOnceWith(id);
  });

  it('have a letter of their own for each page, which moves no rows', () => {
    const keys = WITH_KEY.map((item) => item.goKey);
    expect(new Set(keys).size).toBe(keys.length);
    expect(keys.join('')).toMatch(/^[a-z]+$/);
    expect(keys.join('')).not.toMatch(/[gjk]/);
  });

  it('need the G, right before the letter', () => {
    vi.useFakeTimers();
    render(<Keys />);
    press('i');
    press('g');
    press('x');
    press('i'); // the x ended it
    press('g');
    vi.advanceTimersByTime(1501);
    press('i');
    expect(goTo).not.toHaveBeenCalled();
    press('g');
    vi.advanceTimersByTime(1400);
    press('i');
    expect(goTo).toHaveBeenCalledOnce();
  });
});

describe('the keys keep out of the way', () => {
  const tryAll = (target, extra) => ['?', 'j', 'g', 'i'].map((key) => press(key, extra, target).defaultPrevented);
  const nothing = () => {
    expect(goTo).not.toHaveBeenCalled();
    expect(dialogs.open).not.toHaveBeenCalled();
  };

  it.each([
    ['a text field', <input key="a" data-testid="here" />],
    ['a search field', <input key="b" type="search" data-testid="here" />],
    ['a text area', <textarea key="c" data-testid="here" />],
    ['a dropdown, which finds its options by letter', <select key="d" data-testid="here" />],
    ['an editable text', <div key="e" contentEditable suppressContentEditableWarning><b data-testid="here">x</b></div>],
    ['a menu', <div key="f" role="menu"><button type="button" data-testid="here">x</button></div>],
    ['the copilot', <div key="g" className="copilot-window"><button type="button" data-testid="here">x</button></div>],
  ])('in %s', (_, field) => {
    render(<>{list}{field}<Keys /></>);
    expect(tryAll(screen.getByTestId('here'))).toEqual([false, false, false, false]);
    nothing();
  });

  it.each([['ctrlKey'], ['metaKey'], ['altKey'], ['isComposing']])('with %s', (modifier) => {
    render(<>{list}<Keys /></>);
    expect(tryAll(document.body, { [modifier]: true })).toEqual([false, false, false, false]);
    nothing();
  });

  it('over an open dialog', () => {
    render(<>{list}<Modal ariaLabel="Open"><button type="button">In it</button></Modal><Keys /></>);
    expect(tryAll(screen.getByRole('button', { name: 'In it' }))).toEqual([false, false, false, false]);
    nothing();
  });

  it('on the sign-in screen', () => {
    render(<>{list}<Keys active={false} admin /></>);
    expect(tryAll(document.body)).toEqual([false, false, false, false]);
    expect(press('k', { ctrlKey: true }).defaultPrevented).toBe(false);
    nothing();
  });

  it('when somebody turned them off, while Ctrl+K stays', () => {
    render(<>{list}<Keys /></>);
    setSingleKeys(false);
    expect(tryAll(document.body)).toEqual([false, false, false, false]);
    nothing();
    press('k', { ctrlKey: true });
    expect(dialogs.open).toHaveBeenCalledWith('palette');
    setSingleKeys(true);
    press('?', { shiftKey: true });
    expect(dialogs.open).toHaveBeenCalledWith('shortcuts');
  });

  it('but not on a checkbox, where letters mean nothing', () => {
    render(<>{list}<input type="checkbox" data-testid="here" /><Keys /></>);
    expect(press('j', {}, screen.getByTestId('here')).defaultPrevented).toBe(true);
  });

  it('are on in a browser that keeps nothing', () => {
    const read = vi.spyOn(window.Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('blocked'); });
    const write = vi.spyOn(window.Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('blocked'); });
    try {
      expect(singleKeysOn()).toBe(true);
      expect(() => setSingleKeys(false)).not.toThrow();
    } finally {
      read.mockRestore();
      write.mockRestore();
    }
  });
});

describe('the list of keys', () => {
  const show = (admin = true) => render(<ShortcutsModal admin={admin} onClose={vi.fn()} />);

  it('names every page with a key, and the terminal only for an admin', () => {
    const view = show();
    for (const { title, goKey } of WITH_KEY) {
      expect(screen.getByText(title, { selector: 'dd' }).previousSibling).toHaveTextContent(`G then ${goKey.toUpperCase()}`);
    }
    expect(screen.getByText('Open the terminal')).toBeInTheDocument();
    view.unmount();
    show(false);
    expect(screen.queryByText('Open the terminal')).toBeNull();
  });

  it('turns the keys off and on, says so, and remembers it', () => {
    const view = show();
    const box = screen.getByRole('checkbox', { name: /Use keys without/ });
    expect(box).toBeChecked();
    fireEvent.click(box);
    expect(singleKeysOn()).toBe(false);
    expect(screen.getByRole('heading', { name: 'In a list (off)' })).toBeInTheDocument();
    expect(screen.queryByText('Show these keys')).toBeNull();
    view.unmount();
    show();
    expect(screen.getByRole('checkbox', { name: /Use keys without/ })).not.toBeChecked();
    fireEvent.click(screen.getByRole('checkbox', { name: /Use keys without/ }));
    expect(singleKeysOn()).toBe(true);
    expect(screen.getByRole('heading', { name: 'In a list' })).toBeInTheDocument();
  });

  it('agrees with the FAQ', () => {
    const text = FAQ_DATA.find((faq) => faq.id === 'keyboard').bulletPoints[1];
    const said = [...text.matchAll(/\*\*(\w)\*\* for (\w+)/g)].map(([, key, title]) => [key.toLowerCase(), title]);
    expect(said).toHaveLength(3);
    for (const [key, title] of said) expect(NAV_ITEMS.find((item) => item.title === title).goKey).toBe(key);
  });
});

describe('in the app', () => {
  const USER = { id: 'u1', email: 'oncall@example.com', full_name: 'On Call', role: 'admin', org_id: 'org-1' };
  const CLUSTERS = ['prod-eu', 'staging-us'].map((name, i) => ({
    cluster_id: `c-${i}`, name, provider: 'EKS', overall_status: 'Healthy', ready_nodes: 3, total_nodes: 3, total_pods: 40, problematic_pods_count: 0, issues: [],
  }));
  const json = (body) => new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
  function Where() {
    return <output data-testid="where">{useLocation().pathname}</output>;
  }
  const mount = async (entry) => {
    render(<MemoryRouter initialEntries={[entry]}><App /><Where /></MemoryRouter>);
    await screen.findByRole('button', { name: /account and tools$/ });
  };
  beforeEach(() => {
    localStorage.setItem('zelqora_hide_splash', 'true');
    localStorage.setItem('zelqora_token', 'session-token');
    localStorage.setItem('zelqora_user', JSON.stringify(USER));
    vi.stubGlobal('EventSource', class { close() { this.closed = true; } });
    vi.stubGlobal('fetch', vi.fn(async (url) => json(url.startsWith('/api/v1/clusters?') ? CLUSTERS : url === '/api/v1/auth/me' ? USER : [])));
  });
  afterEach(() => vi.unstubAllGlobals());

  it('goes to a page, through its list, and into a row; behind the open cluster the keys rest', async () => {
    await mount('/');
    press('g', {}, document.body);
    press('c', {}, document.body);
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/clusters'));
    expect(screen.getByRole('group', { name: 'Page: Clusters' })).toHaveFocus();
    await screen.findByRole('button', { name: 'Open prod-eu' });
    press('j');
    press('j');
    const row = screen.getByRole('button', { name: 'Open staging-us' });
    expect(row).toHaveFocus();
    fireEvent.click(row); // what Enter does on a focused button
    await screen.findByRole('dialog');
    press('g');
    press('i');
    expect(screen.getByTestId('where')).toHaveTextContent('/clusters');
  });

  it('starts with a link past the menu, which leaves the address alone', async () => {
    await mount('/clusters');
    const skip = screen.getByRole('link', { name: 'Skip to the content' });
    expect(document.querySelector('a[href], button')).toBe(skip);
    expect(fireEvent.click(skip)).toBe(false); // no "#page" in the address
    expect(screen.getByRole('group', { name: 'Page: Clusters' })).toHaveFocus();
    expect(screen.getByTestId('where')).toHaveTextContent('/clusters');
  });

  it('shows the list of keys with "?", from the Help page and from the palette', async () => {
    await mount('/');
    const listed = () => screen.findByRole('dialog', { name: 'Keyboard shortcuts' });
    press('?', { shiftKey: true }, document.body);
    await listed();
    press('?', { shiftKey: true });
    expect(screen.queryByRole('dialog')).toBeNull();
    fireEvent.click(screen.getByRole('link', { name: 'Help' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Keyboard shortcuts' }));
    fireEvent.click(within(await listed()).getByRole('button', { name: 'Close dialog' }));
    press('k', { ctrlKey: true }, document.body);
    fireEvent.click(await screen.findByRole('option', { name: /Show the keyboard shortcuts/ }));
    await listed();
  });
});
