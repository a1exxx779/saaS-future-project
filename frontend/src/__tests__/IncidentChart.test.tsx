// UI item 11: the incidents of each day as columns, with the same figures as text.
import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import IncidentChart, { scaleTop } from '../components/IncidentChart';

const day = (n: number, detected: number | null, resolved: number | null = detected && 1) => ({ date: `2026-12-0${n}`, detected, resolved });

describe('IncidentChart', () => {
  it('draws each day from zero on one scale', () => {
    const { container } = render(<IncidentChart days={[day(1, 2), day(2, 0), day(3, 4)]} />);
    const heights = [...container.querySelectorAll('.zq-chart-column')].map((c) => Number(c.getAttribute('height')));
    expect(heights).toEqual([50, 0, 100]);
    expect(screen.getByText(/^6 in total, the most on .*: 4\./)).toBeInTheDocument();
  });

  it('says a day’s figures when it is pointed at, and has them all in a table', () => {
    const { container } = render(<IncidentChart days={[day(1, 2), day(2, 0), day(3, 4)]} />);
    fireEvent.pointerEnter(container.querySelectorAll('.zq-chart-hit')[2]);
    expect(screen.getByText(/: 4 detected, 1 ended$/)).toBeInTheDocument();
    fireEvent.pointerLeave(container.querySelector('svg') as Element);
    expect(screen.getByText(/in total/)).toBeInTheDocument();
    fireEvent.click(screen.getByText('The same as a table'));
    expect(within(screen.getByRole('table')).getAllByRole('row').slice(1).map((r) => r.lastElementChild?.previousElementSibling?.textContent)).toEqual(['4', '0', '2']);
  });

  it('tells days without a cluster from days without an incident', () => {
    const { container, rerender } = render(<IncidentChart days={[day(1, null), day(2, 3)]} />);
    expect(screen.getByText(/Your first cluster was added on/)).toBeInTheDocument();
    fireEvent.pointerDown(container.querySelectorAll('.zq-chart-hit')[0]);
    expect(screen.getByText(/no cluster was connected yet/)).toBeInTheDocument();

    rerender(<IncidentChart days={[day(1, 0), day(2, 0)]} />);
    expect(screen.getByText('No incident was detected in this time.')).toBeInTheDocument();
    rerender(<IncidentChart days={[day(1, null), day(2, null)]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('ends its scale at a round number', () => {
    expect([0, 1, 3, 5, 9, 11, 45, 230].map(scaleTop)).toEqual([2, 2, 4, 6, 10, 20, 60, 400]);
  });
});
