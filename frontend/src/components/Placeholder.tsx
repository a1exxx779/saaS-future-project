import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import '../styles/placeholder.css';

/*
 * What shows while something loads: its words, and still, grey shapes with the size of what comes, so that nothing jumps
 * when it does. A shape says nothing: it has no figure, no state and no health colour, and screen readers get the words only.
 */

/** How many show now. One that takes the place of another is there at once: what shows already mustn't blink. */
let showing = 0;

const times = (count: number) => Array.from({ length: count }, (_, index) => index);

function Bar({ size = '' }: { size?: '' | 'short' | 'long' | 'badge' | 'button' | 'field' }) {
  return <span className={`zq-ph-bar ${size && `is-${size}`}`} />;
}

export interface PlaceholderProps {
  /** "Loading the nodes…" */
  text: string;
  /** The shapes; without any, two lines of text. */
  children?: ReactNode;
}

/** The words lie on the shapes and take no room of their own. Without shapes they are the first of a few lines. */
export default function Placeholder({ text, children }: PlaceholderProps) {
  const [follows] = useState(() => showing > 0);
  useEffect(() => {
    showing += 1;
    return () => { showing -= 1; };
  }, []);
  return (
    <div className={`zq-ph ${follows ? 'zq-ph--follows' : ''} ${children ? 'zq-ph--over' : ''}`}>
      <p className="zq-ph-text" role="status">{text}</p>
      <div className="zq-ph-shapes" aria-hidden="true">{children || <div className="zq-section-note"><Bar size="long" /></div>}</div>
    </div>
  );
}

export interface ShapeColumn {
  key: string;
  title?: string;
  className?: string;
  /** Lines of text in it. */
  lines?: number;
}

export interface TableShapeProps {
  /** The table's own classes: its shapes then take its layout, also on a phone. */
  className: string;
  columns: ShapeColumn[];
  rows?: number;
}

/** Rows of a table. The titles of its columns come with its rows: until then nobody knows how wide they are. */
export function TableShape({ className, columns, rows = 8 }: TableShapeProps) {
  return (
    <div className="table-scroll zq-ph-rows">
      <table className={className}>
        <thead><tr>{columns.map((c) => <th key={c.key} className={c.className}><Bar size="short" /></th>)}</tr></thead>
        <tbody>
          {times(rows).map((row) => (
            <tr key={row}>
              {columns.map((c, i) => (
                <td key={c.key} data-label={i === 0 ? undefined : c.title} className={`${i === 0 ? 'zq-cell-name' : ''} ${c.className || ''}`}>
                  {times(c.lines || 1).map((line) => <div key={line}><Bar size={c.title === 'State' ? 'badge' : i === 0 ? '' : 'short'} /></div>)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Rows of what needs attention, on the overview, which itself holds back what is below them. */
export function AttentionShape({ rows }: { rows: number }) {
  return (
    <div className="zq-attn-list zq-ph-attention">
      {times(rows).map((row) => (
        <div key={row} className="zq-attn-item">
          <span className="zq-attn-level"><Bar size="badge" /></span>
          <div className="zq-attn-what"><div><Bar /></div><div className="zq-attn-where"><Bar size="long" /></div></div>
          <div className="zq-attn-when"><div><Bar size="short" /></div><div><Bar size="short" /></div></div>
        </div>
      ))}
    </div>
  );
}

/** Rows of a name and its figure, each with its bar below. */
export function ListShape({ rows }: { rows: number }) {
  return (
    <div className="zq-usage-list zq-ph-rows">
      {times(rows).map((row) => (
        <div key={row}><div className="zq-name-value zq-usage-row"><span><Bar /></span><span><Bar size="short" /></span></div><div className="zq-ph-meter" /></div>
      ))}
    </div>
  );
}

/** Cards one below the other, each with a title, what is wrong and a button. */
export function CardsShape({ cards = 1 }: { cards?: number }) {
  return (
    <div className="zq-ph-cards zq-ph-rows">
      {times(cards).map((card) => (
        <div key={card} className="zq-ph-card"><Bar /><Bar size="long" /><Bar size="long" /><Bar size="button" /></div>
      ))}
    </div>
  );
}

/** Figures side by side. */
export function TilesShape({ tiles }: { tiles: number }) {
  return (
    <div className="zq-tiles">
      {times(tiles).map((tile) => (
        <div key={tile} className="zq-tile">
          <div className="zq-tile-title"><Bar /></div><div className="zq-tile-value"><Bar size="short" /></div><div className="zq-tile-note"><Bar size="long" /></div>
        </div>
      ))}
    </div>
  );
}

/** A chart, or a drawing. */
export function BoxShape({ tall = false }: { tall?: boolean }) {
  return <div className={`zq-ph-box ${tall ? 'is-tall' : ''}`} />;
}

/** The organization's plan: a line for each limit. */
export function PlanShape() {
  return (
    <div className="zq-plan-rows">
      {times(3).map((row) => (
        <div key={row}><div className="zq-plan-count"><Bar /><Bar size="short" /></div><div className="zq-plan-note"><Bar size="long" /></div></div>
      ))}
    </div>
  );
}

/** What was found, below its title: two lines, and four on a phone. */
export function LinesShape() {
  return (
    <div className="zq-gitops-detail" aria-hidden="true">
      {times(4).map((line) => <div key={line} className={line > 1 ? 'zq-ph-phone' : undefined}><Bar size="long" /></div>)}
    </div>
  );
}

/** The button of a panel whose note says that it loads. */
export function ButtonShape() {
  return <div aria-hidden="true"><Bar size="button" /></div>;
}

/** Fields of a form, two side by side where there is room, and its button. */
export function FormShape({ fields }: { fields: number }) {
  return (
    <div className="zq-ph-form">
      <div className="zq-tiles zq-tiles--fields">
        {times(fields).map((field) => <div key={field} className="zq-ph-field"><Bar size="short" /><Bar size="field" /></div>)}
      </div>
      <Bar size="button" />
    </div>
  );
}

/** One incident: its title and facts, its steps, and the copilot beside them. */
export function IncidentShape() {
  return (
    <>
      <div className="zq-inc-head">
        <div><div className="zq-inc-title"><Bar /></div><div className="zq-inc-pod"><Bar size="long" /></div></div>
        <div className="zq-inc-badges"><Bar size="badge" /><Bar size="badge" /></div>
      </div>
      <div className="zq-inc-facts">{times(5).map((fact) => <div key={fact}><Bar size="short" /><br /><Bar /></div>)}</div>
      <div className="zq-inc-columns">
        <div className="zq-ph-cards">
          {times(3).map((step) => <div key={step} className="zq-ph-step"><Bar /><Bar size="long" /><Bar size="long" /></div>)}
        </div>
        <BoxShape tall />
      </div>
    </>
  );
}
