export interface DiscoveryVideo {
  aweme_id: string;
  desc: string;
  /** The description in Vietnamese, once the app has translated it. */
  desc_vi?: string;
  author: string;
  cover_url: string;
  likes: number;
  comments: number;
  shares: number;
  collects: number;
  followers: number;
  duration_s: number;
  width: number;
  height: number;
  create_time: number;
  already_used: boolean;
  /** Weighted engagement per hour since the video was posted. */
  rate: number;
  /** No earlier scan had shown this video. */
  is_new: boolean;
  /** Only on kept videos: how far the copy on this computer is, and where it is. */
  save_state?: "downloading" | "done" | "failed";
  save_progress?: number;
  saved_path?: string;
}

export interface DiscoverySettings {
  /** Douyin's own filters; they go into the address of the search page. */
  tab: "general" | "video";
  /** 0 relevance, 1 most liked, 2 newest. */
  sort_type: number;
  /** Posted within this many days, 0 for any time. */
  publish_time: number;
  /** 0 any, 1 under a minute, 2 one to five minutes, 3 over five. */
  duration: number;
  /** 0 any, 1 followed accounts, 2 recently watched, 3 not yet watched. */
  scope: number;
  /** 0 any, 1 videos only. */
  content: number;
  profile_id: string;
  keywords: string[];
  auto_enabled: boolean;
  search_hours: number;
  /** Leave out videos an earlier scan listed, and scroll further for others. */
  skip_seen: boolean;
}

export interface DiscoverySnapshot {
  settings: DiscoverySettings;
  status: {
    busy: boolean;
    task: string;
    message: string;
    error: string;
    last_search_at: number;
    next_run_at: number;
  };
  /** What the latest scan found, in Douyin's order. */
  videos: DiscoveryVideo[];
  /** The videos the person keeps, newest first. */
  saved?: DiscoveryVideo[];
}

export interface VideoFilters {
  minLikes: number;
  minSeconds: number;
  /** 0 for no upper limit. */
  maxSeconds: number;
  verticalOnly: boolean;
  hideUsed: boolean;
}

export const DEFAULT_FILTERS: VideoFilters = {
  minLikes: 0,
  minSeconds: 0,
  maxSeconds: 0,
  verticalOnly: false,
  hideUsed: true,
};

export function filterVideos(videos: DiscoveryVideo[], filters: VideoFilters): DiscoveryVideo[] {
  return videos.filter(
    (video) =>
      video.likes >= filters.minLikes &&
      video.duration_s >= filters.minSeconds &&
      (filters.maxSeconds <= 0 || video.duration_s <= filters.maxSeconds) &&
      (!filters.verticalOnly || video.height > video.width) &&
      (!filters.hideUsed || !video.already_used),
  );
}

export type SortKey = "likes" | "shares" | "collects" | "rate" | "create_time";

export interface Sort {
  key: SortKey;
  descending: boolean;
}

/** Largest first, then smallest first, then back to the order the scan gave. */
export function nextSort(current: Sort | null, key: SortKey): Sort | null {
  if (current?.key !== key) return { key, descending: true };
  return current.descending ? { key, descending: false } : null;
}

export function sortVideos(videos: DiscoveryVideo[], sort: Sort | null): DiscoveryVideo[] {
  if (!sort) return videos;
  const value = (video: DiscoveryVideo) => video[sort.key];
  return [...videos].sort((left, right) => (sort.descending ? value(right) - value(left) : value(left) - value(right)));
}

const STORAGE_KEY = "dyna-discovery-filters";

export function loadFilters(): VideoFilters {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}") as Record<string, unknown>;
    // Only filters that still exist: an older version also saved others.
    const known = Object.fromEntries(Object.entries(saved).filter(([key]) => key in DEFAULT_FILTERS));
    const filters: VideoFilters = { ...DEFAULT_FILTERS, ...known };
    return filters;
  } catch {
    return DEFAULT_FILTERS;
  }
}

export function saveFilters(filters: VideoFilters): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(filters));
  } catch {
    // Remembering the filters is a convenience only.
  }
}

export function compactNumber(value: number): string {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 10_000) return `${Math.round(value / 1000)}K`;
  if (value >= 1000) return `${(value / 1000).toFixed(1)}K`;
  return String(Math.round(value));
}

/** "12 phút trước", "5 giờ trước" or "3 ngày trước" for a Unix time in the past. */
export function sinceText(seconds: number, l: (vi: string, en: string, zh: string) => string, now = Date.now() / 1000): string {
  if (!seconds) return "-";
  const passed = Math.max(0, now - seconds);
  if (passed < 3600) {
    const minutes = Math.floor(passed / 60);
    return l(`${minutes} phút trước`, `${minutes} min ago`, `${minutes} 分钟前`);
  }
  if (passed < 86400) {
    const hours = Math.floor(passed / 3600);
    return l(`${hours} giờ trước`, `${hours} h ago`, `${hours} 小时前`);
  }
  const days = Math.floor(passed / 86400);
  return l(`${days} ngày trước`, `${days} days ago`, `${days} 天前`);
}

export const videoLink = (id: string) => `https://www.douyin.com/video/${id}`;
