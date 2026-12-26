/** How much of `max` the value is, as a thin bar. The figure itself stands beside it, so the bar is hidden from screen readers. */
export default function Bar({ value, max }: { value: number; max: number }) {
  if (!(max > 0)) return null;
  return <svg className="zq-bar" aria-hidden="true"><rect width={`${Math.max(0, Math.min(100, (value / max) * 100))}%`} height="100%" /></svg>;
}
