import { entryOf, isOffered, pagePath } from '../navigation';
import type { Visitor } from '../navigation';
import { isPlainClick } from '../utils/plainClick';

export interface PageTabsProps {
  activeTab: string;
  setActiveTab: (id: string) => void;
  user?: Visitor;
}

/** The pages of the menu entry that is open, when it has more than one. Links, as in the menu: each has its own address. */
export default function PageTabs({ activeTab, setActiveTab, user }: PageTabsProps) {
  const { title, pages: all } = entryOf(activeTab);
  const pages = all.filter((page) => page.id === activeTab || isOffered(page, user));
  if (pages.length < 2) return null;
  return (
    <nav className={`zq-page-tabs${pages.length > 3 ? ' zq-page-tabs--many' : ''}`} aria-label={`${title}: pages`}>
      {pages.map((page) => (
        <a
          key={page.id}
          href={pagePath(page.id)}
          aria-current={page.id === activeTab ? 'page' : undefined}
          onClick={(e) => {
            if (!isPlainClick(e)) return;
            e.preventDefault();
            setActiveTab(page.id);
          }}
        >
          {page.title}
        </a>
      ))}
    </nav>
  );
}
