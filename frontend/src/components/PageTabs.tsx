import { entryOf, pagePath } from '../navigation';
import { isPlainClick } from '../utils/plainClick';

export interface PageTabsProps {
  activeTab: string;
  setActiveTab: (id: string) => void;
}

/** The pages of the menu entry that is open, when it has more than one. Links, as in the menu: each has its own address. */
export default function PageTabs({ activeTab, setActiveTab }: PageTabsProps) {
  const { title, pages } = entryOf(activeTab);
  if (pages.length < 2) return null;
  return (
    <nav className="zq-page-tabs" aria-label={`${title}: pages`}>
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
