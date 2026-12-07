// State for the "download from links" dialog: a list of links, each moving from
// checking, to ready, to downloading, to added to the library. Kept free of React
// and of requests so every transition can be verified on its own.

import type { VideoLinkInfo, VideoLinkJob } from "./api";

export type ItemStatus =
  | "inspecting"
  | "ready"
  | "queued"
  | "downloading"
  | "processing"
  | "importing"
  | "done"
  | "error";

export interface QueueItem {
  id: string;
  url: string;
  status: ItemStatus;
  info: VideoLinkInfo | null;
  jobId: string;
  progress: number;
  downloadedBytes: number;
  totalBytes: number;
  speed: number;
  error: string;
  /** The guest session was already recreated once for this item. */
  retried: boolean;
  /** The name the person typed for the saved file; null while the title from the site is kept. */
  name: string | null;
  fileName: string;
  filePath: string;
  hasAudio: boolean;
}

export type QueueAction =
  | { type: "add"; urls: string[] }
  | { type: "inspected"; id: string; info: VideoLinkInfo }
  | { type: "inspectFailed"; id: string; error: string }
  | { type: "starting"; id: string }
  | { type: "jobStarted"; id: string; job: VideoLinkJob }
  | { type: "jobUpdate"; id: string; job: VideoLinkJob }
  | { type: "importing"; id: string }
  | { type: "imported"; id: string; fileName: string; filePath?: string; hasAudio: boolean }
  | { type: "failed"; id: string; error: string }
  | { type: "sessionRetry"; id: string }
  | { type: "retry"; id: string }
  | { type: "rename"; id: string; name: string }
  | { type: "cancelled"; id: string }
  | { type: "remove"; id: string };

export const MAX_ITEMS = Number.POSITIVE_INFINITY;

export const ACTIVE: readonly ItemStatus[] = ["queued", "downloading", "processing"];

export function isActive(item: QueueItem): boolean {
  return ACTIVE.includes(item.status);
}

export function isBusy(item: QueueItem): boolean {
  return isActive(item) || item.status === "importing";
}

function blank(id: string, url: string): QueueItem {
  return {
    id, url, status: "inspecting", info: null, jobId: "", progress: 0, downloadedBytes: 0, totalBytes: 0,
    speed: 0, error: "", retried: false, name: null, fileName: "", filePath: "", hasAudio: true,
  };
}

function nextId(items: QueueItem[], fresh: QueueItem[], url: string): string {
  const prefix = `item-${url}#`;
  let highest = -1;
  for (const item of [...items, ...fresh]) {
    if (item.id.startsWith(prefix)) highest = Math.max(highest, Number(item.id.slice(prefix.length)) || 0);
  }
  return `${prefix}${highest + 1}`;
}

function patch(items: QueueItem[], id: string, change: (item: QueueItem) => QueueItem): QueueItem[] {
  let touched = false;
  const next = items.map((item) => {
    if (item.id !== id) return item;
    touched = true;
    return change(item);
  });
  return touched ? next : items;
}

function fromJob(item: QueueItem, job: VideoLinkJob): QueueItem {
  const base = {
    ...item,
    jobId: job.id || item.jobId,
    progress: Math.max(0, Math.min(100, job.progress || 0)),
    downloadedBytes: job.downloaded_bytes || 0,
    totalBytes: job.total_bytes || 0,
    speed: job.speed || 0,
  };
  switch (job.status) {
    case "queued":
      return { ...base, status: "queued" };
    case "downloading":
      return { ...base, status: "downloading" };
    case "processing":
      return { ...base, status: "processing" };
    case "completed":
      return { ...base, status: "importing", progress: 100 };
    case "cancelled":
      return { ...base, status: item.info ? "ready" : "inspecting", jobId: "", progress: 0, speed: 0 };
    default:
      return { ...base, status: "error", error: job.error || "", speed: 0 };
  }
}

export function reduceQueue(items: QueueItem[], action: QueueAction): QueueItem[] {
  switch (action.type) {
    case "add": {
      // A link that is already waiting, running or failed is not added twice; one that has
      // finished may be added again (for example to save it to another folder).
      const known = new Set(items.filter((item) => item.status !== "done").map((item) => item.url));
      const fresh: QueueItem[] = [];
      for (const url of action.urls) {
        if (known.has(url) || items.length + fresh.length >= MAX_ITEMS) continue;
        known.add(url);
        fresh.push(blank(nextId(items, fresh, url), url));
      }
      return fresh.length ? [...items, ...fresh] : items;
    }
    case "inspected": {
      const index = items.findIndex((item) => item.id === action.id);
      const updated = patch(items, action.id, (item) => ({
        ...item,
        status: item.status === "inspecting" ? "ready" : item.status,
        info: action.info,
        url: action.info.url || item.url,
        error: "",
      }));
      // A post with several videos: this line is the first video, and a line is added for each of the others (the link carries the
      // position, "#video=2"), each checked and downloaded like any other link.
      const total = Math.max(1, Math.trunc(action.info.videos ?? 1));
      if (index < 0 || total < 2 || !/#video=\d+$/.test(action.info.url || "")) return updated;
      const base = action.info.url.replace(/#video=\d+$/, "");
      const known = new Set(updated.filter((item) => item.status !== "done").map((item) => item.url));
      const extra: QueueItem[] = [];
      for (let number = 2; number <= total; number += 1) {
        const url = `${base}#video=${number}`;
        if (known.has(url) || updated.length + extra.length >= MAX_ITEMS) continue;
        known.add(url);
        extra.push(blank(nextId(updated, extra, url), url));
      }
      if (!extra.length) return updated;
      const next = [...updated];
      next.splice(index + 1, 0, ...extra);
      return next;
    }
    case "inspectFailed":
      return patch(items, action.id, (item) => ({ ...item, status: "error", error: action.error, info: null }));
    case "rename":
      return patch(items, action.id, (item) => (item.status === "ready" ? { ...item, name: action.name } : item));
    case "starting":
      return patch(items, action.id, (item) => (
        item.status === "ready" ? { ...item, status: "queued", progress: 0, error: "", jobId: "" } : item
      ));
    case "jobStarted":
    case "jobUpdate":
      return patch(items, action.id, (item) => {
        if (action.type === "jobUpdate" && !isActive(item) && item.status !== "importing") return item;
        return fromJob({ ...item, error: "" }, action.job);
      });
    case "importing":
      return patch(items, action.id, (item) => ({ ...item, status: "importing" }));
    case "imported":
      return patch(items, action.id, (item) => ({
        ...item, status: "done", progress: 100, speed: 0, fileName: action.fileName, filePath: action.filePath ?? "", hasAudio: action.hasAudio, error: "",
      }));
    case "failed":
      return patch(items, action.id, (item) => ({ ...item, status: "error", error: action.error, speed: 0, jobId: "" }));
    case "sessionRetry":
      return patch(items, action.id, (item) => ({ ...item, retried: true, status: "queued", progress: 0, error: "", jobId: "" }));
    case "retry":
      return patch(items, action.id, (item) => (
        item.status === "error"
          ? { ...item, status: item.info ? "ready" : "inspecting", error: "", jobId: "", progress: 0, retried: false }
          : item
      ));
    case "cancelled":
      return patch(items, action.id, (item) => ({
        ...item, status: item.info ? "ready" : "inspecting", jobId: "", progress: 0, speed: 0, error: "",
      }));
    case "remove":
      return items.filter((item) => item.id !== action.id);
    default:
      return items;
  }
}

export interface QueueSummary {
  total: number;
  inspecting: number;
  ready: number;
  active: number;
  importing: number;
  done: number;
  failed: number;
}

export function summarize(items: QueueItem[]): QueueSummary {
  const summary: QueueSummary = { total: items.length, inspecting: 0, ready: 0, active: 0, importing: 0, done: 0, failed: 0 };
  for (const item of items) {
    if (item.status === "inspecting") summary.inspecting += 1;
    else if (item.status === "ready") summary.ready += 1;
    else if (isActive(item)) summary.active += 1;
    else if (item.status === "importing") summary.importing += 1;
    else if (item.status === "done") summary.done += 1;
    else if (item.status === "error") summary.failed += 1;
  }
  return summary;
}

/** The name to save under, or "" when the video keeps the name it comes with. */
export function chosenName(item: QueueItem): string {
  const typed = (item.name ?? "").trim();
  return typed && typed !== item.info?.title.trim() ? typed : "";
}

/** The link set can be downloaded when at least one link is ready and nothing is half-way. */
export function canStart(summary: QueueSummary): boolean {
  return summary.ready > 0;
}

/** Everything the person asked for has finished, one way or the other. */
export function isFinished(summary: QueueSummary): boolean {
  return summary.total > 0 && summary.inspecting + summary.ready + summary.active + summary.importing === 0;
}
