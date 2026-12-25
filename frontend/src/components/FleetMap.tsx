import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, Box, List, Maximize, Minus, Plus, RotateCcw, RotateCw } from 'lucide-react';
import { podsPerBlock } from '../fleet3d/layout';
import type { ThingInfo } from '../fleet3d/layout';
import type { FleetCluster } from '../hooks/useClusters';
import { useClusterDetail } from '../hooks/useClusterDetail';
import type { ClusterDetailState } from '../hooks/useClusterDetail';
import { useNow } from '../hooks/useNow';
import { soundFx } from '../utils/audioFx';
import type { ClusterHealth } from '../utils/clusterHealth';
import { describeFreshness, lastReportAt, timeAgo } from '../utils/clusterState';
import { clusterContents, hasContents, mapCluster } from '../utils/fleetMap';
import FleetMapCard from './FleetMapCard';
import { ClusterList, ContentsList } from './FleetMapList';
import FleetStage from './FleetStage';
import type { StageControls } from './FleetStage';

const VIEW_KEY = 'zelqora_fleet_view';
const LEGEND: [ClusterHealth, string][] = [['healthy', 'Healthy'], ['warning', 'Warning'], ['critical', 'Critical'], ['offline', 'No data']];
const WORST_FIRST: ClusterHealth[] = ['critical', 'warning', 'offline'];
const WHY = {
  unsupported: 'This browser can’t draw the 3D view, so the list is shown.',
  lost: 'The browser stopped drawing the 3D view, so the list is shown.',
};

const savedView = (): '3d' | 'list' => {
  try {
    return localStorage.getItem(VIEW_KEY) === 'list' ? 'list' : '3d';
  } catch {
    return '3d'; // storage is blocked
  }
};

/** Loads what is in the open cluster, and hands it up. Keyed by the cluster, so one's answer is never shown as another's. */
function OpenCluster({ summary, onAnswer }: { summary: FleetCluster; onAnswer: (answer: ClusterDetailState | null) => void }) {
  const { detail, error, reload } = useClusterDetail(summary);
  useEffect(() => { onAnswer({ detail, error, reload }); }, [detail, error, reload, onAnswer]);
  useEffect(() => () => onAnswer(null), [onAnswer]);
  return null;
}

export interface FleetMapProps {
  clusters: FleetCluster[];
  /** Opens the cluster's window, with its incidents and fixes. */
  onSelectCluster: (cluster: FleetCluster) => void;
}

/** The clusters as a place in 3D, each of which opens, and the same as a list. */
export default function FleetMap({ clusters, onSelectCluster }: FleetMapProps) {
  const now = useNow();
  const [view, setView] = useState(savedView);
  const [failed, setFailed] = useState<keyof typeof WHY | null>(null);
  const [wantedId, setWantedId] = useState<string | null>(null);
  const [answer, setAnswer] = useState<ClusterDetailState | null>(null);
  const [hovered, setHovered] = useState<ThingInfo | null>(null);
  const sectionRef = useRef<HTMLElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const stageRef = useRef<StageControls>(null);

  const mapped = useMemo(() => clusters.map(mapCluster), [clusters]);
  const summary = clusters.find((c) => (c.cluster_id || c.id) === wantedId); // gone when it was removed, or the search hides it
  const openId = summary ? wantedId : null;
  const open = mapped.find((c) => c.id === openId);
  const detail = openId ? answer?.detail : null;
  const contents = useMemo(() => (detail ? clusterContents(detail) : null), [detail]);
  const known = contents && hasContents(contents) ? contents : null;
  const in3d = view === '3d' && !failed;
  const troubled = WORST_FIRST.flatMap((health) => mapped.filter((c) => c.health === health));

  const lastReport = useCallback((id: string) => {
    const cluster = clusters.find((c) => (c.cluster_id || c.id) === id);
    if (cluster?.is_mock) return 'Demo data';
    const at = cluster ? lastReportAt(cluster) : null;
    return at === null ? 'Never' : timeAgo(at, now);
  }, [clusters, now]);

  const show = (id: string | null) => {
    soundFx.playClick();
    setHovered(null);
    setWantedId(id);
  };
  const choose = (next: '3d' | 'list') => {
    soundFx.playClick();
    setHovered(null);
    setFailed(null); // 3D again: another try
    setView(next);
    try {
      localStorage.setItem(VIEW_KEY, next);
    } catch { /* storage is blocked: the choice lasts until the page closes */ }
  };
  const fullScreen = () => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else sectionRef.current?.requestFullscreen?.().catch(() => {}); // refused: it stays as it is
  };
  const details = (cluster: FleetCluster) => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {}); // the window would open behind it
    onSelectCluster(cluster);
  };

  // The button that opened or closed a cluster may be gone: the focus goes to the heading, which says where one is now.
  const lastOpen = useRef(openId);
  useEffect(() => {
    if (lastOpen.current === openId) return;
    lastOpen.current = openId;
    if (document.activeElement === document.body) titleRef.current?.focus({ preventScroll: true });
  }, [openId]);

  const nextProblem = () => {
    const at = troubled.findIndex((c) => c.id === openId);
    show(troubled[(at + 1) % troubled.length].id);
  };
  const shown: ThingInfo | null = hovered || (open ? { kind: 'cluster', cluster: open } : null);
  const nothingKnown = open?.label === 'No report yet' ? 'Nothing is known about it until its agent reports.' : 'Its last report holds no nodes or namespaces.';
  const trouble = answer?.error && (
    <div className="zq-map-error" role="alert">
      <span>Couldn’t load what is in it: {answer.error}</span>
      <button type="button" className="btn btn-secondary" onClick={answer.reload}>Try again</button>
    </div>
  );
  const inside = answer?.error && !known ? null
    : !detail ? <p role="status">Loading what is in it…</p>
      : !known && <p>{nothingKnown}</p>;

  return (
    <section
      ref={sectionRef}
      className={`zq-page-card zq-map ${in3d ? 'is-3d' : ''}`}
      aria-labelledby="fleet-map-title"
      onKeyDown={(e) => { if (e.key === 'Escape' && openId && !document.fullscreenElement) show(null); }}
    >
      {summary && <OpenCluster key={openId} summary={summary} onAnswer={setAnswer} />}
      {in3d && (
        <FleetStage
          clusters={mapped}
          openId={openId}
          contents={known}
          panels={sectionRef}
          controls={stageRef}
          onHover={setHovered}
          onOpen={show}
          onFail={setFailed}
        />
      )}
      <div className="zq-map-head" data-over-map>
        {open && <button type="button" className="btn btn-secondary" onClick={() => show(null)}><ArrowLeft size={15} aria-hidden="true" />All clusters</button>}
        <div>
          <h2 id="fleet-map-title" ref={titleRef} tabIndex={-1} className="zq-page-title">{open ? open.name : 'Your clusters'}</h2>
          <p className="zq-section-note">
            {open
              ? `${open.label}. ${open.ready} of ${open.nodes} nodes ready, ${open.pods} ${open.pods === 1 ? 'pod' : 'pods'}. ${summary?.is_mock ? 'Demo data.' : `Last report: ${lastReport(open.id).toLowerCase()}.`}`
              : `${mapped.length} ${mapped.length === 1 ? 'cluster' : 'clusters'}, ${troubled.length || 'none'} ${troubled.length === 1 ? 'needs' : 'need'} a look. ${describeFreshness(clusters, now)}`}
          </p>
        </div>
      </div>
      {in3d && shown && (
        <div className="zq-map-card" data-over-map>
          <FleetMapCard thing={shown} contents={known} lastReport={lastReport}>
            {!open ? <p>Click to open it.</p> : !hovered && (
              <>
                {inside || trouble || <p>Point at a tower, a namespace or a node, or tap it.</p>}
                {known && podsPerBlock(known) > 1 && <p>It is so large that each block stands for about {podsPerBlock(known)} pods.</p>}
                {summary?.is_remediating && <p>A fix is running in it.</p>}
                <button type="button" className="btn btn-secondary" onClick={() => summary && details(summary)}>Incidents and fixes</button>
              </>
            )}
          </FleetMapCard>
        </div>
      )}
      {!in3d && (
        <div className="zq-map-list">
          {failed && <p className="zq-section-note" role="status">{WHY[failed]}</p>}
          {!open ? <ClusterList clusters={mapped} lastReport={lastReport} onOpen={show} /> : (
            <>
              <button type="button" className="btn btn-secondary" onClick={() => summary && details(summary)}>Incidents and fixes</button>
              {open.label === 'Offline' && <p className="zq-section-note">It stopped reporting. What is shown is from its last report.</p>}
              {trouble}
              {inside || (known && <ContentsList contents={known} />)}
            </>
          )}
        </div>
      )}
      <div className="zq-map-foot">
        <div className="zq-map-bar" data-over-map>
          <div className="zq-map-views" role="group" aria-label="View">
            <button type="button" className="btn btn-secondary" aria-pressed={in3d} onClick={() => choose('3d')}><Box size={15} aria-hidden="true" />3D</button>
            <button type="button" className="btn btn-secondary" aria-pressed={!in3d} onClick={() => choose('list')}><List size={15} aria-hidden="true" />List</button>
          </div>
          {in3d && (
            <>
              <button type="button" className="btn btn-secondary" aria-label="Turn left" onClick={() => stageRef.current?.turn(-0.4)}><RotateCcw size={15} aria-hidden="true" /></button>
              <button type="button" className="btn btn-secondary" aria-label="Turn right" onClick={() => stageRef.current?.turn(0.4)}><RotateCw size={15} aria-hidden="true" /></button>
              <button type="button" className="btn btn-secondary" aria-label="Zoom in" onClick={() => stageRef.current?.zoom(0.75)}><Plus size={15} aria-hidden="true" /></button>
              <button type="button" className="btn btn-secondary" aria-label="Zoom out" onClick={() => stageRef.current?.zoom(1.33)}><Minus size={15} aria-hidden="true" /></button>
              <button type="button" className="btn btn-secondary" aria-label="Full screen" onClick={fullScreen}><Maximize size={15} aria-hidden="true" /></button>
              <button type="button" className="btn btn-secondary" onClick={() => stageRef.current?.reset()}>Reset view</button>
            </>
          )}
          {troubled.length > 0 && <button type="button" className="btn btn-secondary" onClick={nextProblem}>Next problem</button>}
        </div>
        {!open && (
          <ul className="zq-map-legend" data-over-map>
            {LEGEND.map(([health, word]) => (
              <li key={health}><span className={`pulse-dot ${health}`} aria-hidden="true" />{word} {mapped.filter((c) => c.health === health).length}</li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
