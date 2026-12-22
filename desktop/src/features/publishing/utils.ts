import type { Job, PlatformKey } from "../../shared/types";

export const PLATFORM_LABELS: Record<PlatformKey, string> = {
  tiktok: "TikTok",
  youtube: "YouTube",
  facebook: "Facebook Reels",
  x: "X",
  instagram: "Instagram Reels",
  threads: "Threads",
};

export const MAX_PHOTOS = 10;
export const PHOTO_PLATFORMS: readonly string[] = ["facebook", "instagram", "threads"];

/** Adds picked files to the publish list: each video is its own post, pictures picked together make one post. */
export function addToDraft(current: PublishItemDraft[], selected: string[]): PublishItemDraft[] {
  const known = new Set(current.flatMap((item) => [item.file_path, ...(item.image_paths ?? [])]));
  const fresh = selected.filter((path) => {
    if (known.has(path)) return false;
    known.add(path);
    return true;
  });
  const blank = (file_path: string) => ({ file_path, caption: "", scheduled_at: "", source_type: "local" as const });
  const photos = fresh.filter((path) => /\.(jpe?g|png)$/i.test(path));
  const added: PublishItemDraft[] = fresh.filter((path) => !photos.includes(path)).map(blank);
  for (let start = 0; start < photos.length; start += MAX_PHOTOS) {
    const group = photos.slice(start, start + MAX_PHOTOS);
    added.push({ ...blank(group[0]), image_paths: group });
  }
  return [...current, ...added];
}

/** The pictures of one post changed (added, removed, reordered); null when none is left. */
export function withImages(item: PublishItemDraft, images: string[]): PublishItemDraft | null {
  const next = Array.from(new Set(images)).slice(0, MAX_PHOTOS);
  return next.length ? { ...item, file_path: next[0], image_paths: next } : null;
}

export type PublishItemDraft = {
  file_path: string;
  caption: string;
  original_description?: string;
  scheduled_at: string;
  /** Optional cover image (a local .jpg/.png/.webp path). */
  cover_path?: string;
  /** Set for a photo post: its pictures in order. ``file_path`` is the first and names the post. */
  image_paths?: string[];
  /** Empty: YouTube takes its title from the description. */
  youtube_title?: string;
  source_type?: "local" | "douyin";
  selection_id?: string;
  video_id?: string;
  source_url?: string;
  thumbnail_url?: string;
  author_nickname?: string;
};

export function fileName(filePath: string) {
  return filePath.split(/[\\/]/).pop() || filePath;
}

export function directoryName(filePath: string) {
  const parts = filePath.split(/[\\/]/);
  return parts.slice(0, -1).join("\\");
}

export function minimumScheduleValue() {
  const date = new Date(Date.now() + 120_000);
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}

export function localDateValue(date: Date) {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 10);
}

export function localDateTimeValue(date: Date) {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}

export function defaultScheduleDate() {
  return localDateValue(new Date(Date.now() + 24 * 60 * 60 * 1000));
}

export function defaultBatchName(now = new Date()) {
  const pad = (value: number) => String(value).padStart(2, "0");
  return `Lô video ${pad(now.getDate())}/${pad(now.getMonth() + 1)}/${now.getFullYear()} ${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`;
}

export function parseScheduleTimes(value: string) {
  const matches = value
    .split(/[,;\s]+/)
    .map((item) => item.trim())
    .filter(Boolean);
  const valid = matches.filter((item) => /^([01]\d|2[0-3]):[0-5]\d$/.test(item));
  return [...new Set(valid)].sort();
}

function minuteOfDay(value: string) {
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(value)) return -1;
  const [hour, minute] = value.split(":").map(Number);
  return hour * 60 + minute;
}

export function buildRandomSchedule(
  itemCount: number,
  startDate: string,
  videosPerDay: number,
  fromTime: string,
  toTime: string,
  options: { now?: number; random?: () => number; dayInterval?: number } = {},
) {
  if (itemCount <= 0) return [];
  const fromMinute = minuteOfDay(fromTime);
  const toMinute = minuteOfDay(toTime);
  if (fromMinute < 0 || toMinute < 0 || toMinute <= fromMinute) return [];
  const perDay = Math.max(1, Math.min(10, Math.trunc(videosPerDay || 1)));
  const dayStep = Math.max(1, Math.min(30, Math.trunc(options.dayInterval || 1)));
  if (toMinute - fromMinute + 1 < perDay) return [];
  const start = new Date(`${startDate}T00:00:00`);
  if (!Number.isFinite(start.getTime())) return [];

  const random = options.random || Math.random;
  const minimum = (options.now ?? Date.now()) + 120_000;
  const maximum = (options.now ?? Date.now()) + 365 * 24 * 60 * 60 * 1000;
  const values: string[] = [];
  let dayOffset = 0;
  while (values.length < itemCount && dayOffset <= 365) {
    const candidates: number[] = [];
    for (let minute = fromMinute; minute <= toMinute; minute += 1) {
      const candidate = new Date(start);
      candidate.setDate(start.getDate() + dayOffset);
      candidate.setHours(Math.floor(minute / 60), minute % 60, 0, 0);
      const timestamp = candidate.getTime();
      if (timestamp > minimum && timestamp <= maximum) candidates.push(timestamp);
    }
    for (let index = candidates.length - 1; index > 0; index -= 1) {
      const swapIndex = Math.floor(Math.max(0, Math.min(0.999999, random())) * (index + 1));
      [candidates[index], candidates[swapIndex]] = [candidates[swapIndex], candidates[index]];
    }
    const daily = candidates.slice(0, Math.min(perDay, itemCount - values.length)).sort((left, right) => left - right);
    values.push(...daily.map((timestamp) => localDateTimeValue(new Date(timestamp))));
    dayOffset += dayStep;
  }
  return values.length === itemCount ? values : [];
}

export function sourceFileName(job: Job) {
  const label = String(job.source_label || "");
  return label.includes(" · ") ? label.split(" · ").slice(1).join(" · ") : label || job.video_id;
}

export function publishedAt(job: Pick<Job, "status" | "platforms" | "updated_at">): string | undefined {
  if (job.status !== "completed") return undefined;
  let latest: string | undefined;
  let latestTime = -Infinity;
  for (const result of Object.values(job.platforms || {})) {
    if (result.status !== "success" || !result.updated_at) continue;
    const time = Date.parse(result.updated_at);
    if (time > latestTime) {
      latest = result.updated_at;
      latestTime = time;
    }
  }
  return latest || job.updated_at;
}

/** What each platform allows in a caption; X counts CJK and emoji double and every link as 23. */
export const CAPTION_LIMITS: Partial<Record<string, number>> = { tiktok: 2200, youtube: 5000, x: 280, instagram: 2200, threads: 500 };

export function captionLength(platform: string, text: string): number {
  if (platform !== "x") return Array.from(text).length;
  let total = 0;
  let rest = text.replace(/https?:\/\/[^\s<>"']+/gi, () => {
    total += 23;
    return "";
  });
  for (const ch of rest) {
    const code = ch.codePointAt(0) ?? 0;
    total += code <= 0x10ff || (code >= 0x2000 && code <= 0x200d) ? 1 : 2;
  }
  rest = "";
  return total;
}

export function hashtagCount(text: string): number {
  return (text.match(/#[^\s#@]+/g) || []).length;
}
