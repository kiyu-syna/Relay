import type { ProfileConfig } from "../../shared/types";

export type TrackingSource = NonNullable<ProfileConfig["tracking_sources"]>[number];
export type SourcePlatform = TrackingSource["platform"];

export const SOURCE_PLATFORMS: SourcePlatform[] = ["tiktok", "douyin", "youtube", "facebook", "instagram"];

export const SOURCE_PLATFORM_NAME: Record<SourcePlatform, string> = {
  tiktok: "TikTok",
  douyin: "Douyin",
  youtube: "YouTube",
  facebook: "Facebook",
  instagram: "Instagram",
};

/** Pages of the sites that are never an account (a link to one video, the home feed...). */
const INSTAGRAM_RESERVED = new Set(["p", "reel", "reels", "tv", "explore", "stories", "accounts", "direct", "about"]);
const FACEBOOK_RESERVED = new Set([
  "watch",
  "reel",
  "reels",
  "groups",
  "events",
  "marketplace",
  "gaming",
  "share",
  "stories",
  "photo",
  "photo.php",
  "story.php",
  "permalink.php",
  "login",
  "home.php",
]);

function parseLink(value: string): URL | null {
  const text = value.trim();
  if (!/[a-z0-9-]+\.[a-z]{2,}\//i.test(text) && !/^https?:\/\//i.test(text)) return null;
  try {
    return new URL(/^https?:\/\//i.test(text) ? text : `https://${text}`);
  } catch {
    return null;
  }
}

function pathParts(url: URL) {
  return url.pathname.split("/").filter(Boolean).map(decodeURIComponent);
}

export function normalizeTikTokUsername(value: unknown) {
  let username = String(value || "").trim();
  const urlMatch = username.match(/tiktok\.com\/@([^/?#\s]+)/i);
  if (urlMatch?.[1]) username = urlMatch[1];
  return username
    .replace(/^@+/, "")
    .split(/[/?#\s]/)[0]
    .trim();
}

/** `@handle`, a `UC…` channel id, or `c/name` / `user/name` for old custom links. */
export function normalizeYouTubeChannel(value: unknown) {
  const text = String(value || "").trim();
  const url = parseLink(text);
  if (url) {
    if (!/(^|\.)youtube\.com$/i.test(url.hostname)) return "";
    const [first = "", second = ""] = pathParts(url);
    if (first.startsWith("@")) return first;
    if (first === "channel" && second) return second;
    if ((first === "c" || first === "user") && second) return `${first}/${second}`;
    return "";
  }
  const legacy = text.match(/^(c|user)\/([^/?#\s]+)/);
  if (legacy) return `${legacy[1]}/${legacy[2]}`;
  const raw = text.split(/[/?#\s]/)[0];
  if (/^UC[\w-]{22}$/.test(raw)) return raw;
  const handle = raw.replace(/^@+/, "");
  return handle ? `@${handle}` : "";
}

export function normalizeInstagramUsername(value: unknown) {
  const text = String(value || "").trim();
  const url = parseLink(text);
  const raw = url ? (/instagram\.com$/i.test(url.hostname) ? pathParts(url)[0] || "" : "") : text;
  const username = raw.replace(/^@+/, "").split(/[/?#\s]/)[0];
  return INSTAGRAM_RESERVED.has(username.toLowerCase()) ? "" : username;
}

/** The page's name in its link, or the number of a `profile.php?id=` page. */
export function normalizeFacebookPage(value: unknown) {
  const text = String(value || "").trim();
  const url = parseLink(text);
  let raw = text;
  if (url) {
    if (!/(^|\.)(facebook|fb)\.com$/i.test(url.hostname)) return "";
    const parts = pathParts(url);
    if (parts[0] === "profile.php") return /^\d+$/.test(url.searchParams.get("id") || "") ? url.searchParams.get("id")! : "";
    if (parts[0] === "people" && /^\d+$/.test(parts[2] || "")) return parts[2];
    raw = parts[0] || "";
  }
  const page = raw.replace(/^@+/, "").split(/[/?#\s]/)[0];
  return FACEBOOK_RESERVED.has(page.toLowerCase()) ? "" : page;
}

export function normalizeDouyinSecUid(value: unknown) {
  const text = String(value || "").trim();
  const url = parseLink(text);
  if (url) {
    const parts = pathParts(url);
    return /douyin\.com$/i.test(url.hostname) && parts[0] === "user" ? parts[1] || "" : "";
  }
  return text.split(/[?#\s]/)[0];
}

/** The account a source points at, normalised the way the backend saves it. */
export function sourceAccount(source: TrackingSource) {
  switch (source.platform) {
    case "douyin":
      return normalizeDouyinSecUid(source.sec_uid);
    case "tiktok":
      return normalizeTikTokUsername(source.unique_id || source.profile_url);
    case "youtube":
      return normalizeYouTubeChannel(source.unique_id || source.profile_url);
    case "instagram":
      return normalizeInstagramUsername(source.unique_id || source.profile_url);
    case "facebook":
      return normalizeFacebookPage(source.unique_id || source.profile_url);
    default:
      return "";
  }
}

/** The platform a pasted link belongs to; "" when it is a bare name that fits several platforms. */
export function detectSourcePlatform(value: string): SourcePlatform | "" {
  const text = value.trim();
  const url = parseLink(text);
  if (url) {
    const host = url.hostname.toLowerCase();
    if (/(^|\.)tiktok\.com$/.test(host)) return "tiktok";
    if (/(^|\.)douyin\.com$/.test(host)) return "douyin";
    if (/(^|\.)(youtube\.com|youtu\.be)$/.test(host)) return "youtube";
    if (/(^|\.)(facebook|fb)\.com$/.test(host)) return "facebook";
    if (/(^|\.)instagram\.com$/.test(host)) return "instagram";
    return "";
  }
  if (/^UC[\w-]{22}$/.test(text)) return "youtube";
  if (/^MS4wLjAB/.test(text)) return "douyin";
  return "";
}

/**
 * One source from a pasted line: a channel link, or a name for the chosen platform.
 * Returns null when the line names no account (a link to a single video, for example).
 */
export function sourceFromInput(value: string, fallback: SourcePlatform): TrackingSource | null {
  const platform = detectSourcePlatform(value) || fallback;
  const draft: TrackingSource =
    platform === "douyin"
      ? { platform, sec_uid: normalizeDouyinSecUid(value) }
      : { platform, unique_id: value.trim(), profile_url: "", sec_uid: "" };
  const account = sourceAccount(draft);
  if (!account) return null;
  return platform === "douyin"
    ? { platform, sec_uid: account }
    : { platform, unique_id: account, profile_url: "", sec_uid: "" };
}

/** What the account box of a source row shows. */
export function sourceInputValue(source: TrackingSource) {
  if (source.platform === "douyin") return String(source.sec_uid || "");
  const raw = String(source.unique_id || "").trim();
  if (source.platform === "tiktok" || source.platform === "instagram") {
    if (raw.startsWith("@")) return raw;
    const name = sourceAccount(source);
    return name ? `@${name}` : raw;
  }
  return raw || String(source.profile_url || "");
}

export function tiktokInputValue(source: TrackingSource) {
  const rawUniqueId = String(source.unique_id || "").trim();
  if (rawUniqueId.startsWith("@")) return rawUniqueId;
  const username = normalizeTikTokUsername(rawUniqueId || source.profile_url);
  return username ? `@${username}` : "";
}

export function sourceIdentity(source: TrackingSource) {
  const identity = sourceAccount(source);
  return identity ? `${source.platform}:${identity.toLocaleLowerCase()}` : "";
}
