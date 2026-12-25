export interface Size {
  width: number;
  height: number;
}

export interface Box extends Size {
  left: number;
  top: number;
}

const EDGE = 12; // free space along the window's edge
const GAP = 14; // between what is pointed at and the card
const PAD = 5; // around what is pointed at

/** The part of the window to leave lit around an element: a little larger than it, and never past the window's edge. */
export function litBox(target: Box, view: Size): Box {
  const left = Math.max(target.left - PAD, 2);
  const top = Math.max(target.top - PAD, 2);
  return {
    left,
    top,
    width: Math.max(Math.min(target.left + target.width + PAD, view.width - 2) - left, 0),
    height: Math.max(Math.min(target.top + target.height + PAD, view.height - 2) - top, 0),
  };
}

/** Where a card goes: beside what it points at, without covering it when there is room, and always inside the window. */
export function placeCard(target: Box | null, card: Size, view: Size): { left: number; top: number } {
  const within = (at: number, size: number, room: number) => Math.max(EDGE, Math.min(at, room - size - EDGE));
  const x = (at: number) => within(at, card.width, view.width);
  const y = (at: number) => within(at, card.height, view.height);
  if (!target) return { left: x((view.width - card.width) / 2), top: y((view.height - card.height) / 2) };

  const right = target.left + target.width + GAP;
  const below = target.top + target.height + GAP;
  const above = target.top - GAP - card.height;
  // Beside a menu entry: under it, the card would cover the next ones.
  if (right < view.width / 3 && right + card.width + EDGE <= view.width) return { left: right, top: y(target.top) };
  if (below + card.height + EDGE <= view.height) return { left: x(target.left), top: below };
  if (above >= EDGE) return { left: x(target.left), top: above };
  return { left: x(view.width), top: y(view.height) }; // it fills the window: in its corner
}
