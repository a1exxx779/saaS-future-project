import { Link } from 'react-router-dom';
import { pagePath, pageTitle } from '../navigation';
import type { TabId } from '../types/api';

const STEPS: { page: TabId; does: string }[] = [
  { page: 'rules', does: 'Say which fixes may run on each cluster, and whether you are asked first.' },
  { page: 'runbooks', does: 'Add fixes of your own, made of steps. They follow the rules too.' },
  { page: 'approvals', does: 'Decide on the fixes that wait for your yes or no.' },
];

/** What the pages about fixes are for, in the order they are used, with the one that is open marked. */
export default function AutomationGuide({ here }: { here: TabId }) {
  return (
    <ol className="zq-guide" aria-label="How fixes work, in order">
      {STEPS.map(({ page, does }) => (
        <li key={page} aria-current={page === here ? 'step' : undefined}>
          {page === here ? <strong>{pageTitle(page)}</strong> : <Link to={pagePath(page)}>{pageTitle(page)}</Link>}
          <span>{does}</span>
        </li>
      ))}
    </ol>
  );
}
