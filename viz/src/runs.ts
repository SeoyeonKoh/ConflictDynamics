// What a run is called, and its summary as the server sends it (run_summary.py). Shared by the
// replay list, the viewer's bar and the summary page.
import { t } from './i18n';

export interface Stats { n: number; mean: number | null; std: number | null; min: number | null; max: number | null }
export type IdleKind = 'no_workable' | 'waiting_approval' | 'other_idle';
export interface Summary {
  run: string; scenario: string | null; status: string; tick: number; day: number; day_span: number;
  log: { tick: number; day: number; agent: string; name: string; action: string; text: string }[];
  agents: { id: string; name: string }[];
  tasks: {
    total: number; done: number; started: number; done_before_start: number; completion_pct: number;
    mean_progress_pct: number; by_status: Record<string, number>; on_time: number; late: number; overdue_open: number;
  };
  idle: {
    work_ticks: number; idle_ticks: number; idle_pct: number; counts: Record<IdleKind, number>;
    pct_of_work: Record<IdleKind, number>; share_of_idle: Record<IdleKind, number>;
    per_agent: Record<string, Record<IdleKind, number> & { work_ticks: number }>;
  };
  stress: Stats & {
    agents: { agent: string; stress: number }[];
    timeline: { tick: number; day: number; mean: number; min: number; max: number }[];
    daily: { day: number; mean: number }[];
  };
  relations: Stats & {
    edges: number; pairs: number; negative_edges: number; negative_pairs: number; conflict_threshold: number; conflict_pairs: number;
    mutual_negative_pairs: number; grievances: number;
    histogram: { from: number; to: number; n: number }[];
    changes: { from: string; to: string; start: number; now: number; delta: number }[];
  };
}

/** A run's folder as a URL path: each segment encoded, the slashes kept. */
export const runPath = (run: string) => run.split('/').map(encodeURIComponent).join('/');

/** `<experiment>/<scenario>/replicate-<n>` taken apart; a folder of another shape is its own experiment. */
export function runParts(run: string): { experiment: string; scenario: string; replicate: number | null } {
  const found = run.match(/^(.+)\/([^/]+)\/replicate-(\d+)$/);
  return found ? { experiment: found[1], scenario: found[2], replicate: Number(found[3]) }
    : { experiment: run, scenario: run.split('/').at(-1)!, replicate: null };
}

/** "r10_auth_cross · 반복 9": the name a run goes by everywhere. */
export function runName(run: string): string {
  const { scenario, replicate } = runParts(run);
  return replicate === null ? scenario : `${scenario} · ${t('replicateN', { n: replicate })}`;
}
