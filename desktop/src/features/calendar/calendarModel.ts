import type { CalendarItem, CalendarMove, CalendarProfile } from "../../shared/types/calendar";
import type { PlatformKey } from "../../shared/types";

const PLATFORMS: PlatformKey[] = ["tiktok", "facebook", "youtube"];
/** The backend refuses times closer to now than this. */
export const MIN_LEAD_MS = 5 * 60_000;

export function pad(value: number) {
  return String(value).padStart(2, "0");
}

/** Local calendar day as YYYY-MM-DD. */
export function dayKey(date: Date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function parseDayKey(key: string) {
  const [year, month, day] = key.split("-").map(Number);
  return new Date(year, month - 1, day);
}

export function startOfDay(date: Date) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate());
}

export function addDays(date: Date, days: number) {
  const next = new Date(date);
  next.setDate(next.getDate() + days);
  return next;
}

/** Six Monday-first weeks that contain the month (42 days). */
export function monthGrid(year: number, month: number) {
  const first = new Date(year, month, 1);
  const offset = (first.getDay() + 6) % 7;
  const start = addDays(first, -offset);
  return Array.from({ length: 42 }, (_, index) => addDays(start, index));
}

/** ISO range covering the whole grid, so days of the neighbouring months are filled too. */
export function gridRange(year: number, month: number) {
  const days = monthGrid(year, month);
  return { start: days[0].toISOString(), end: addDays(days[41], 1).toISOString() };
}

export function groupByDay<T extends { scheduled_at: string }>(items: T[]) {
  const groups = new Map<string, T[]>();
  for (const item of items) {
    const when = new Date(item.scheduled_at);
    if (Number.isNaN(when.getTime())) continue;
    const key = dayKey(when);
    groups.set(key, [...(groups.get(key) || []), item]);
  }
  for (const list of groups.values()) {
    list.sort((a, b) => new Date(a.scheduled_at).getTime() - new Date(b.scheduled_at).getTime());
  }
  return groups;
}

export function timeLabel(iso: string) {
  const when = new Date(iso);
  return Number.isNaN(when.getTime()) ? "" : `${pad(when.getHours())}:${pad(when.getMinutes())}`;
}

function atTime(day: Date, hours: number, minutes: number) {
  return new Date(day.getFullYear(), day.getMonth(), day.getDate(), hours, minutes, 0, 0);
}

/**
 * Time for a video dropped on ``day``: keep its time of day, or use the profile's first default
 * hour. On today, a time that has already gone moves to the next free 5-minute step after the
 * minimum lead. Returns null for days that are over.
 */
export function timeForDrop(
  item: { scheduled_at?: string; profile_id: string },
  day: Date,
  profiles: Record<string, CalendarProfile>,
  now = new Date(),
): string | null {
  const today = startOfDay(now);
  if (startOfDay(day).getTime() < today.getTime()) return null;
  let hours = 17;
  let minutes = 0;
  const previous = item.scheduled_at ? new Date(item.scheduled_at) : null;
  if (previous && !Number.isNaN(previous.getTime())) {
    hours = previous.getHours();
    minutes = previous.getMinutes();
  } else {
    const first = profiles[item.profile_id]?.publish_hours?.[0] || "17:00";
    const [h, m] = first.split(":").map(Number);
    hours = Number.isFinite(h) ? h : 17;
    minutes = Number.isFinite(m) ? m : 0;
  }
  let target = atTime(day, hours, minutes);
  const earliest = new Date(now.getTime() + MIN_LEAD_MS);
  if (target.getTime() < earliest.getTime()) {
    if (startOfDay(day).getTime() !== today.getTime()) return null;
    const stepped = new Date(Math.ceil(earliest.getTime() / 300_000) * 300_000);
    if (startOfDay(stepped).getTime() !== today.getTime()) return null;
    target = stepped;
  }
  return target.toISOString();
}

export function moveFor(
  item: CalendarItem,
  day: Date,
  profiles: Record<string, CalendarProfile>,
  now = new Date(),
): CalendarMove | null {
  const when = timeForDrop(item, day, profiles, now);
  return when ? { profile_id: item.profile_id, video_id: item.video_id, scheduled_at: when } : null;
}

/** Smallest positive daily limit among the platforms a video goes to (0 = no limit). */
export function dailyCap(profile: CalendarProfile | undefined, platforms: PlatformKey[] = []) {
  if (!profile) return 0;
  const list = platforms.length ? platforms : profile.enabled_platforms;
  const caps = list.map((platform) => profile.daily_limits?.[platform] || 0).filter((cap) => cap > 0);
  return caps.length ? Math.min(...caps) : 0;
}

export type DayLoad = { count: number; over: boolean; limit: number };

/** How many videos a day holds, and whether any profile is over its daily limit. */
export function dayLoad(items: CalendarItem[], profiles: Record<string, CalendarProfile>): DayLoad {
  const perProfile = new Map<string, CalendarItem[]>();
  for (const item of items) perProfile.set(item.profile_id, [...(perProfile.get(item.profile_id) || []), item]);
  let over = false;
  let limit = 0;
  for (const [profileId, list] of perProfile) {
    const caps = list.map((item) => dailyCap(profiles[profileId], item.enabled_platforms || [])).filter(Boolean);
    const cap = caps.length ? Math.min(...caps) : 0;
    if (cap) {
      limit = limit ? Math.min(limit, cap) : cap;
      if (list.length > cap) over = true;
    }
  }
  return { count: items.length, over, limit };
}

/** Calendar days with no scheduled video, counted from today up to the last scheduled day. */
export function daysCovered(items: Array<{ scheduled_at: string; status: string }>, now = new Date()) {
  const future = items
    .filter((item) => item.status === "scheduled")
    .map((item) => new Date(item.scheduled_at))
    .filter((when) => !Number.isNaN(when.getTime()) && when.getTime() >= now.getTime());
  if (!future.length) return 0;
  const last = future.reduce((a, b) => (a.getTime() > b.getTime() ? a : b));
  return Math.max(0, Math.round((startOfDay(last).getTime() - startOfDay(now).getTime()) / 86_400_000) + 1);
}

export function itemKey(item: { profile_id: string; video_id: string }) {
  return `${item.profile_id}:${item.video_id}`;
}

export { PLATFORMS };
