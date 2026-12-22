import type { Task, Alarm } from '../store';
export interface Segment {
  id: number;
  slot: number;
  start: number;
  end: number;
  codec: string;
  fps: number;
  missing: boolean;
  offset?: number;
  until?: number;
}
export interface Interval {
  start: number;
  end: number;
}
export interface Clip extends Segment {
  origin: number;
}
export interface Day extends Interval {
  latest: number | null;
  segments: Segment[];
}
export interface Filter {
  date: string;
  text: string;
  person: string;
  slot: number;
  type: string;
}
export function stamp(s: string) {
  return new Date(s.replace(' ', 'T')).getTime();
}
export function alarmTime(a: Alarm) {
  return stamp(a.date + ' ' + a.time);
}
export function taskMatch(t: Task, f: Filter) {
  return (
    !!t.started_at &&
    [t.id, t.object, t.equipment, t.station].join(' ').toLowerCase().includes(f.text.trim().toLowerCase()) &&
    [t.operator, t.guard].join(' ').includes(f.person.trim())
  );
}
export function merge<T extends Interval>(list: T[], gap = 0): Interval[] {
  const out: Interval[] = [];
  for (const s of [...list].sort((a, b) => a.start - b.start)) {
    const last = out.at(-1);
    if (last && last.end + gap >= s.start) last.end = Math.max(last.end, s.end);
    else out.push({ start: s.start, end: s.end });
  }
  return out;
}
export function windows(day: Day, f: Filter, tasks: Task[], alarms: Alarm[]) {
  const limit = f.type === 'task' || !!f.text || !!f.person;
  const relevant = tasks.filter((t) => taskMatch(t, f));
  if (f.type === 'alarm') {
    const ids = new Set(relevant.map((t) => t.id));
    return merge(
      alarms
        .filter((a) => !limit || ids.has(a.task))
        .map((a) => ({ start: alarmTime(a) - 15000, end: alarmTime(a) + 15000 })),
    );
  }
  if (!limit) return [{ start: day.start, end: day.end }];
  return merge(
    relevant.map((t) => ({
      start: stamp(t.started_at!),
      end: t.ended_at ? stamp(t.ended_at) + 1000 : day.end,
    })),
  );
}
export function cut(day: Day, allowed: Interval[], slot: number) {
  const clips: Clip[] = [];
  let i = 0;
  for (const s of day.segments) {
    if (s.slot !== slot || s.missing) continue;
    while (i < allowed.length && allowed[i].end <= s.start) i++;
    for (let j = i; j < allowed.length && allowed[j].start < s.end; j++) {
      const start = Math.max(day.start, s.start, allowed[j].start);
      const end = Math.min(day.end, s.end, allowed[j].end);
      if (end > start) clips.push({ ...s, origin: s.start, start, end });
    }
  }
  return clips;
}
export function at(list: Clip[], ms: number) {
  let lo = 0,
    hi = list.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (list[mid].start <= ms) lo = mid + 1;
    else hi = mid;
  }
  const item = list[lo - 1];
  return item && ms < item.end ? item : undefined;
}
