import { useContext, useEffect, useId, useMemo, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';
import { ChevronDown, ChevronUp, Lightbulb, Search } from 'lucide-react';
import { CopyButton } from '../components/CopyValue';
import PagePanel from '../components/PagePanel';
import { AddressContext, useTypedParam } from '../hooks/useAddress';
import { useView } from '../hooks/useView';
import { soundFx } from '../utils/audioFx';
import { count } from '../utils/words';
import { FAQ_CATEGORIES, FAQ_DATA } from './faqContent';
import type { FaqCategoryId, FaqEntry } from './faqContent';
import '../styles/faq.css';

type Category = 'all' | FaqCategoryId;

const CATEGORIES: { id: Category; label: string; questions: number }[] = [
  { id: 'all', label: 'All', questions: FAQ_DATA.length },
  ...(Object.keys(FAQ_CATEGORIES) as FaqCategoryId[]).map((id) => ({
    id, label: FAQ_CATEGORIES[id], questions: FAQ_DATA.filter((faq) => faq.category === id).length,
  })),
];

/** What an address may say: the topic, and the open question ("none": all are closed). */
const FIRST: Record<'topic' | 'question', string> = { topic: 'all', question: FAQ_DATA[0].id };
const ALLOWED = { topic: CATEGORIES.map(({ id }) => id), question: ['none', ...FAQ_DATA.map((faq) => faq.id)] };

/** Everything a question says, for the search: its text without the ** and ` marks. */
const searchText = (faq: FaqEntry) =>
  [faq.question, faq.answer, faq.tip, ...(faq.bulletPoints || []), ...(faq.steps || []).map((step) => step.title), ...faq.tags]
    .filter(Boolean).join('\n').replace(/\*\*|`/g, '').toLowerCase();

/** Text with **bold** and `code` (also inside bold) shown as such. */
function FormattedText({ text }: { text: string }) {
  return (
    <>
      {text.split(/(\*\*.+?\*\*|`[^`]+`)/g).map((part, i) => {
        if (part.startsWith('**')) return <strong key={i} className="zq-faq-strong"><FormattedText text={part.slice(2, -2)} /></strong>;
        if (part.startsWith('`')) return <code key={i} className="zq-faq-code">{part.slice(1, -1)}</code>;
        return part;
      })}
    </>
  );
}

function Answer({ faq }: { faq: FaqEntry }) {
  return (
    <div id={`faq-answer-${faq.id}`} className="zq-faq-answer">
      {faq.answer.split('\n\n').map((paragraph) => <p key={paragraph}><FormattedText text={paragraph} /></p>)}
      {faq.bulletPoints && (
        <ul>{faq.bulletPoints.map((point) => <li key={point}><FormattedText text={point} /></li>)}</ul>
      )}
      {faq.steps?.map((step) => (
        <div key={step.title} className="zq-faq-step">
          <div className="zq-between"><span>{step.title}</span><CopyButton label={step.title} value={step.code} className="zq-btn-sm" /></div>
          {/* Scrolls sideways when a command is long, so the keyboard has to reach it. */}
          <pre tabIndex={0} role="region" aria-label={step.title}><code>{step.code}</code></pre>
        </div>
      ))}
      {faq.tip && <p className="zq-faq-tip"><Lightbulb size={16} aria-hidden="true" /><span><FormattedText text={faq.tip} /></span></p>}
    </div>
  );
}

export interface FaqPageProps {
  onOpenCopilot?: () => void;
  onOpenDocs?: () => void;
  onOpenTour?: () => void;
  /** The list of keys. A phone doesn't offer it. */
  onOpenShortcuts?: () => void;
}

/** The guides, and how ZELQORA works as questions and answers (their text is in faqContent.ts). */
export default function FaqPage({ onOpenCopilot, onOpenDocs, onOpenTour, onOpenShortcuts }: FaqPageProps) {
  const { text: query, setText: setQuery } = useTypedParam(useContext(AddressContext), 'find', null);
  const [{ topic: category, question: openId }, show] = useView(FIRST, { allowed: ALLOWED, resets: null });
  const [listOpen, setListOpen] = useState(false);
  const [active, setActive] = useState(-1);
  /** The question chosen from the search, to go to once it is on the page. */
  const [goTo, setGoTo] = useState<string | null>(openId === FIRST.question || openId === 'none' ? null : openId); // a link to an answer
  const listId = useId();
  const searchBox = useRef<HTMLDivElement>(null);

  const words = query.toLowerCase().trim();
  const shown = useMemo(
    () => FAQ_DATA.filter((faq) => (category === 'all' || faq.category === category) && (!words || searchText(faq).includes(words))),
    [category, words],
  );
  const matches = useMemo(
    () => (words ? FAQ_DATA.filter((faq) => faq.question.toLowerCase().includes(words) || faq.tags.some((tag) => tag.toLowerCase().includes(words))).slice(0, 6) : []),
    [words],
  );
  const showList = listOpen && matches.length > 0;

  const choose = (faq: FaqEntry) => {
    soundFx.playClick();
    show({ topic: 'all', question: faq.id });
    setQuery('');
    setListOpen(false);
    setGoTo(faq.id);
  };
  useEffect(() => {
    if (!goTo) return;
    const card = document.getElementById(`faq-card-${goTo}`);
    card?.scrollIntoView?.({ block: 'start' });
    card?.querySelector('button')?.focus({ preventScroll: true });
    setGoTo(null);
  }, [goTo]);

  const onKeyDown = (e: KeyboardEvent) => {
    if (!showList) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const next = active + (e.key === 'ArrowDown' ? 1 : -1);
      setActive(next < 0 ? matches.length - 1 : next % matches.length);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (matches[active]) choose(matches[active]);
    } else if (e.key === 'Escape') {
      setListOpen(false);
    }
  };

  useEffect(() => {
    const onPress = (e: MouseEvent) => {
      if (!searchBox.current?.contains(e.target as Node)) setListOpen(false);
    };
    document.addEventListener('mousedown', onPress);
    return () => document.removeEventListener('mousedown', onPress);
  }, []);

  const copilot = onOpenCopilot && (
    <button type="button" className="btn btn-primary" onClick={() => { soundFx.playClick(); onOpenCopilot(); }}>Ask the copilot</button>
  );

  const guides = [
    { name: 'Setup guide', text: 'How to connect a cluster, step by step, with the commands to copy.', open: onOpenDocs },
    { name: 'Product tour', text: 'Points at the main places on the screen, one after the other.', open: onOpenTour },
    { name: 'Keyboard shortcuts', text: 'Every key there is, and a switch for the ones that get in your way.', open: onOpenShortcuts },
  ].filter(({ open }) => open);

  return (
    <div className="zq-stack-lg">
      {guides.length > 0 && (
        <PagePanel title="Guides">
          <ul className="zq-guides">
            {guides.map(({ name, text, open }) => (
              <li key={name}>
                <button type="button" className="btn btn-secondary" onClick={() => { soundFx.playClick(); open?.(); }}>{name}</button>
                <span className="zq-section-note">{text}</span>
              </li>
            ))}
          </ul>
        </PagePanel>
      )}

      <PagePanel
        title="Questions and answers" note="How ZELQORA connects to your clusters, what it can see and change, and how accounts, fixes, costs and AI work."
        actions={copilot}
      >
        <div className="zq-faq-search" ref={searchBox}>
          <Search size={16} aria-hidden="true" />
          <input
            type="text" className="form-input" placeholder="For example OOM, SAML or Secrets" value={query} role="combobox" aria-label="Search the FAQ" aria-autocomplete="list"
            aria-expanded={showList} aria-controls={listId} aria-activedescendant={showList && matches[active] ? `${listId}-${active}` : undefined}
            onFocus={() => setListOpen(true)} onKeyDown={onKeyDown}
            onChange={(e) => { setQuery(e.target.value); setListOpen(true); setActive(-1); }}
          />
          {query && <button type="button" className="btn btn-secondary zq-btn-sm" onClick={() => { setQuery(''); setListOpen(false); }}>Clear</button>}
          <div id={listId} role="listbox" aria-label="Matching questions" className="zq-faq-matches" hidden={!showList}>
            {showList && matches.map((faq, i) => (
              // The keyboard chooses with the arrow keys and Enter, from the search field.
              <div key={faq.id} id={`${listId}-${i}`} role="option" aria-selected={active === i} onClick={() => choose(faq)} onMouseEnter={() => setActive(i)}>
                <span>{faq.question}</span>
                <span className="zq-faq-kind">{FAQ_CATEGORIES[faq.category]}</span>
              </div>
            ))}
          </div>
        </div>
        <div className="zq-faq-categories" role="group" aria-label="Topic">
          {CATEGORIES.map(({ id, label, questions }) => (
            <button key={id} type="button" className="btn btn-secondary zq-btn-sm" aria-pressed={category === id} onClick={() => { soundFx.playClick(); show({ topic: id }); }}>
              {label} <span className="zq-faq-count">{questions}</span>
            </button>
          ))}
        </div>
        <p className="zq-section-note" role="status">{count(shown.length, 'question', 'questions')}</p>
      </PagePanel>

      {shown.length === 0 ? (
        <PagePanel title="No question matches" note="Try other words, or ask the copilot.">
          <div className="zq-row-wrap">
            <button type="button" className="btn btn-secondary" onClick={() => { setQuery(''); show({ topic: 'all' }); }}>Show all questions</button>
            {copilot}
          </div>
        </PagePanel>
      ) : (
        <div className="zq-faq-list">
          {shown.map((faq) => {
            const open = openId === faq.id;
            return (
              <div key={faq.id} id={`faq-card-${faq.id}`} className="zq-faq-card">
                <h3>
                  <button type="button" aria-expanded={open} aria-controls={`faq-answer-${faq.id}`} onClick={() => { soundFx.playClick(); show({ question: open ? 'none' : faq.id }); }}>
                    <span className="zq-faq-question"><span className="zq-faq-kind">{FAQ_CATEGORIES[faq.category]}</span><span>{faq.question}</span></span>
                    {open ? <ChevronUp size={16} aria-hidden="true" /> : <ChevronDown size={16} aria-hidden="true" />}
                  </button>
                </h3>
                {open && <Answer faq={faq} />}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
