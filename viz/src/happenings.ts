// What the ruler marks besides approvals: a conflict starting, someone stepping in, a shock.
import { t, type Key } from './i18n';
import type { Event, Inspect } from './messages';

/** A relation at or below this reads as conflict: `CONFLICT` in src/conflict_sim/run_summary.py. */
const CONFLICT = -0.2;

/** `a` came to see `b` as an adversary; `cause` is what tipped it. */
export interface Conflict { tick: number; a: string; b: string; cause: 'ignored' | 'refused' | 'talk' }

export type Relations = Record<string, Record<string, number>>;

/** Follows every relation from the run's start and says when a pair first turns into a conflict. */
export class Conflicts {
  private met = new Set<string>();
  constructor(private relations: Relations) {}

  /** The conflict this outcome starts, or null. Each pair counts once, whichever side got there. */
  apply(e: Event): Conflict | null {
    const p = e.payload as { a: string; b: string; relation_delta: number; ignored?: boolean; refused?: boolean };
    const mine = this.relations[p.a] ??= {}, pair = [p.a, p.b].sort().join('\t');
    mine[p.b] = Math.max(-1, Math.min(1, (mine[p.b] ?? 0) + p.relation_delta)); // as AgentState.apply_outcome
    if (mine[p.b] > CONFLICT || this.met.has(pair)) return null;
    this.met.add(pair);
    return { tick: e.tick, a: p.a, b: p.b, cause: p.ignored ? 'ignored' : p.refused ? 'refused' : 'talk' };
  }
}

/** The relations a run began with, for recordings whose hello does not carry them: every agent's
 * first panel in `inspect.jsonl`. */
export function startingRelations(inspect: string): Relations {
  const start: Relations = {};
  let first: number | null = null;
  for (const line of inspect.split('\n')) {
    if (!line.trim()) continue;
    const panel = JSON.parse(line) as Inspect;
    if (panel.tick !== (first ??= panel.tick)) break;
    start[panel.agent] ??= Object.fromEntries(panel.relationships.map(r => [r.to, r.relation]));
  }
  return start;
}

const CAUSE: Record<Conflict['cause'], Key> = { ignored: 'cfIgnored', refused: 'cfRefused', talk: 'cfTalk' };
const KIND: Record<string, Key> = {
  dependency_failure: 'edShDependency', deadline_compression: 'edShDeadline', resource_loss: 'edShResource',
  evaluation_announcement: 'edShEvaluation', information_delay: 'edShInfo', requirement_change: 'edShRequirement',
  manager_clarification: 'inClarify', workload_redistribution: 'inWorkload', private_mediation: 'inMediation',
  deadline_adjustment: 'inDeadline', resource_adjustment: 'inResource', executive_direction: 'inExecutive',
  unanswered_reminder: 'inReminder', unanswered_escalation: 'inEscalation',
};

/** "서도윤 → 김하늘 (답을 못 받음)" */
export const conflictText = (c: Conflict, name: (id: string) => string) => `${name(c.a)} → ${name(c.b)} (${t(CAUSE[c.cause])})`;

/** A shock or an intervention in words: "마감 조정 (한지민 → 출시 검토)". `name` knows people and tasks. */
export function happeningText(e: Event, name: (id: string) => string): string {
  const kind = String(e.payload.kind ?? ''), who = e.actors.filter(id => id !== 'scenario').map(name).join(' → ');
  return (KIND[kind] ? t(KIND[kind]) : kind) + (who ? ` (${who})` : '');
}
