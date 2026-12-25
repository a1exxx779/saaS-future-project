import { useEffect, useImperativeHandle, useRef } from 'react';
import type { Ref, RefObject } from 'react';
import type { Label, Thing } from '../fleet3d/layout';
import { createScene } from '../fleet3d/scene';
import type { FleetScene } from '../fleet3d/scene';
import type { ClusterContents, MapCluster } from '../utils/fleetMap';
import { paletteLight } from '../utils/palette';

export interface StageControls {
  zoom: (factor: number) => void;
  turn: (angle: number) => void;
  reset: () => void;
}

export interface FleetStageProps {
  clusters: MapCluster[];
  openId: string | null;
  /** What is inside the open cluster; null while it loads, or when nothing is known. */
  contents: ClusterContents | null;
  /** The panels over the picture: names keep clear of them. */
  panels: RefObject<HTMLElement | null>;
  controls: Ref<StageControls>;
  onHover: (thing: Thing | null) => void;
  onOpen: (id: string) => void;
  /** The browser can't draw it ("unsupported"), or took the graphics away ("lost"). */
  onFail: (why: 'unsupported' | 'lost') => void;
}

type Box = [number, number, number, number];
const REDUCED_MOTION = '(prefers-reduced-motion: reduce)';
/** Where a name may stand, in its own widths and in pixels: its place, then above, beside and below it. */
const PLACES = [[0, 0], [0, -30], [-0.55, 0], [0.55, 0], [-0.55, -30], [0.55, -30], [0, -60], [0, 34]];

/** Puts the names beside what they name: the most important first, and never one over another. */
function createLabels(layer: HTMLElement) {
  const elements = new Map<string, { element: HTMLElement; w: number; h: number }>();
  let shown: HTMLElement[] = [];
  const elementFor = (label: Label) => {
    const key = `${label.tone}|${label.text}|${label.note}`;
    let entry = elements.get(key);
    if (!entry) { // each name keeps its element, so it is measured once
      if (elements.size > 400) {
        elements.clear();
        layer.replaceChildren();
        shown = [];
      }
      const element = document.createElement('div');
      element.className = `zq-map-label ${label.tone && `is-${label.tone}`}`;
      if (label.marked) element.append(Object.assign(document.createElement('span'), { className: `pulse-dot ${label.tone}` }));
      element.append(Object.assign(document.createElement('b'), { textContent: label.text }), Object.assign(document.createElement('span'), { textContent: label.note }));
      layer.append(element);
      entry = { element, w: element.offsetWidth, h: element.offsetHeight };
      elements.set(key, entry);
    }
    return entry;
  };
  return (scene: FleetScene, covered: Box[]) => {
    const width = layer.clientWidth;
    const height = layer.clientHeight;
    const most = width < 720 ? 14 : 45;
    const taken = [...covered];
    const now: HTMLElement[] = [];
    const inView = scene.labels
      .map((label) => ({ label, at: scene.project(label.x, label.y, label.z) }))
      .filter((l): l is { label: Label; at: [number, number, number] } => l.at !== null && l.at[0] > 0 && l.at[0] < width && l.at[1] > 0 && l.at[1] < height)
      .sort((a, b) => a.label.rank - b.label.rank || a.at[2] - b.at[2])
      .slice(0, most * 3);
    for (const { label, at } of inView) {
      if (now.length >= most) break;
      const { element, w, h } = elementFor(label);
      for (const [dx, dy] of label.tone === 'critical' || label.tone === 'warning' ? PLACES : PLACES.slice(0, 1)) {
        const x = at[0] - w / 2 + dx * w;
        const y = at[1] - h + dy;
        const box: Box = [x - 4, y - 3, x + w + 4, y + h + 3];
        if (x < 4 || x + w > width - 4 || y < 4 || y + h > height - 4) continue;
        if (taken.some((t) => box[0] < t[2] && t[0] < box[2] && box[1] < t[3] && t[1] < box[3])) continue;
        taken.push(box);
        now.push(element);
        element.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
        element.style.visibility = 'visible';
        break;
      }
    }
    const kept = new Set(now);
    for (const element of shown) if (!kept.has(element)) element.style.visibility = 'hidden';
    shown = now;
  };
}

/** The drawn part of the 3D view. Everything it shows is also in the list, so it is a picture to assistive technology. */
export default function FleetStage({ clusters, openId, contents, panels, controls, onHover, onOpen, onFail }: FleetStageProps) {
  const stageRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<FleetScene | null>(null);
  const callbacks = useRef({ onHover, onOpen, onFail });
  useEffect(() => { callbacks.current = { onHover, onOpen, onFail }; });

  useEffect(() => {
    const stage = stageRef.current;
    if (!stage) return undefined;
    // Its own canvas for each start: one whose graphics were given back can't be used again.
    const canvas = document.createElement('canvas');
    const layer = document.createElement('div');
    layer.className = 'zq-map-labels';
    stage.append(canvas, layer);
    const place = createLabels(layer);
    const motion = window.matchMedia?.(REDUCED_MOTION);
    const scene = createScene(canvas, {
      tones: {
        healthy: paletteLight('emerald-500'), warning: paletteLight('amber-500'), critical: paletteLight('red-500'), offline: paletteLight('slate-500'),
        line: paletteLight('sky-400').map((v, i) => v * 0.45 + paletteLight('slate-400')[i] * 0.3) as [number, number, number],
      },
      calm: motion?.matches === true,
      onHover: (thing) => callbacks.current.onHover(thing),
      onPick: (thing) => { if (thing.kind === 'cluster') callbacks.current.onOpen(thing.cluster.id); },
      onDraw: () => {
        const origin = layer.getBoundingClientRect();
        const covered = [...(panels.current?.querySelectorAll('[data-over-map]') || [])].map((panel): Box => {
          const r = panel.getBoundingClientRect();
          return [r.left - origin.left, r.top - origin.top, r.right - origin.left, r.bottom - origin.top];
        });
        if (sceneRef.current) place(sceneRef.current, covered);
      },
      onLost: () => callbacks.current.onFail('lost'),
    });
    sceneRef.current = scene;
    if (!scene) callbacks.current.onFail('unsupported');
    const follow = () => scene?.setCalm(motion.matches);
    motion?.addEventListener?.('change', follow);
    return () => {
      motion?.removeEventListener?.('change', follow);
      scene?.destroy();
      sceneRef.current = null;
      canvas.remove();
      layer.remove();
    };
  }, [panels]);

  useEffect(() => { sceneRef.current?.setFleet(clusters); }, [clusters]);
  useEffect(() => {
    if (openId && contents) sceneRef.current?.open(openId, contents);
    else if (!openId) sceneRef.current?.close();
  }, [openId, contents]);

  useImperativeHandle(controls, () => ({
    zoom: (factor) => sceneRef.current?.zoom(factor),
    turn: (angle) => sceneRef.current?.turn(angle),
    reset: () => sceneRef.current?.reset(),
  }), []);

  return <div ref={stageRef} className="zq-map-stage" role="img" aria-label="The clusters in 3D. The List button shows the same information as text." />;
}
