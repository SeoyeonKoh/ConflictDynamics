// One way to say when: "1일차 16:00". The engine counts ticks (15 minutes each, the first at
// 9:00); people see the clock, and the tick number stays in titles and URLs.
import { t } from './i18n';

/** Ticks between two mornings: 8 working hours and 2 overtime ticks (the engine's `day_span`). */
export const DAY_SPAN = 34;
export const OVERTIME = 2;

/** Ticks into a day → "16:00". */
export const hm = (ticks: number) => {
  const minutes = 9 * 60 + 15 * ticks;
  return `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`;
};

/** "1일차 16:00" for a tick counted from the run's start. */
export const dayClock = (tick: number, span = DAY_SPAN) =>
  t('dayClock', { day: Math.floor(tick / span) + 1, clock: hm(tick % span) });

/** The same, without the day when the run has only one. A deadline past the last day's end stays
 * on that day: "17:30", never the next morning. */
export const shortClock = (tick: number, span: number, days: number) => {
  if (tick < 0) return t('beforeRun'); // done before a midweek scenario begins
  const day = Math.min(Math.floor(tick / span), Math.max(days, 1) - 1);
  const clock = hm(tick - day * span);
  return days > 1 ? t('dayClock', { day: day + 1, clock }) : clock;
};

/** How long some ticks are: "45분", "1시간 30분". */
export const duration = (ticks: number) => {
  const h = Math.floor(ticks / 4), m = (ticks % 4) * 15;
  return h && m ? t('durHM', { h, m }) : h ? t('durH', { h }) : t('durM', { m });
};
