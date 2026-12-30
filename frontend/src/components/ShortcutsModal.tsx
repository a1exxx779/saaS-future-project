import { Fragment, useState } from 'react';
import { NAV_ITEMS } from '../navigation';
import { setSingleKeys, singleKeysOn } from '../utils/singleKeys';
import Modal from './Modal';
import '../styles/dialogs.css';

const CTRL = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl';

interface KeyRow {
  /** Pressed together, or one after the other when `then` is set. */
  keys: string[];
  then?: boolean;
  does: string;
}

function Keys({ title, rows, off = false }: { title: string; rows: KeyRow[]; off?: boolean }) {
  return (
    <section className={off ? 'zq-keys is-off' : 'zq-keys'}>
      <h3>{title}{off && ' (off)'}</h3>
      <dl>
        {rows.map(({ keys, then, does }) => (
          <div key={does}>
            <dt>{keys.map((key, i) => <Fragment key={key}>{i > 0 && (then ? ' then ' : ' + ')}<kbd>{key}</kbd></Fragment>)}</dt>
            <dd>{does}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** Every key the app has, and the switch for those without Ctrl. */
export default function ShortcutsModal({ admin, onClose }: { admin: boolean; onClose: () => void }) {
  const [on, setOn] = useState(singleKeysOn);
  const pages = NAV_ITEMS.flatMap((item) => (item.goKey ? [{ keys: ['G', item.goKey.toUpperCase()], then: true, does: item.title }] : []));
  return (
    <Modal onClose={onClose} title="Keyboard shortcuts" maxWidth="720px">
      <label className="zq-check">
        <input type="checkbox" checked={on} onChange={(e) => { setSingleKeys(e.target.checked); setOn(e.target.checked); }} />
        <span>
          Use keys without {CTRL}
          <span className="zq-section-note"> Turn them off if you use speech input, or if they get in the way of another tool. Kept in this browser.</span>
        </span>
      </label>
      <div className="zq-keys-cols">
        <div>
          <Keys
            title="In a list" off={!on}
            rows={[{ keys: ['J'], does: 'Next row' }, { keys: ['K'], does: 'Previous row' }, { keys: ['Enter'], does: 'Open the row' }]}
          />
          <Keys
            title="Everywhere"
            rows={[
              { keys: [CTRL, 'K'], does: 'Go to any page or cluster, or start something' },
              ...(admin ? [{ keys: [CTRL, 'B'], does: 'Open the terminal' }] : []),
              { keys: ['Esc'], does: 'Close a dialog' },
              { keys: ['Tab'], does: 'At the top of a page: skip the menu' },
              ...(on ? [{ keys: ['?'], does: 'Show these keys' }] : []),
            ]}
          />
        </div>
        <Keys title="Go to a page" off={!on} rows={pages} />
      </div>
      <p className="zq-section-note">Keys without {CTRL} do nothing while you type or while a dialog is open. {CTRL} + K finds this list too.</p>
    </Modal>
  );
}
