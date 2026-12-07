// Pure helpers for pasted video links. Mirrors the backend allow-list so the
// dialog can react to a paste before any request is made; the backend remains
// the authority and re-validates every link.

const SUPPORTED_HOSTS = [
  "youtube.com", "youtu.be", "tiktok.com", "bilibili.com", "facebook.com", "fb.watch",
  "instagram.com", "x.com", "twitter.com", "t.co", "streamable.com", "douyin.com", "iesdouyin.com",
  "threads.com", "threads.net",
] as const;

// ASCII only: Chinese share text runs straight on after the link with no space.
const URL_PATTERN = /https?:\/\/[A-Za-z0-9\-._~:/?#[\]@!$&'()*+,;=%]+/gi;
const TRAILING_PUNCTUATION = /[.,;:!?)\]}]+$/;

function isSupportedHost(hostname: string): boolean {
  const host = hostname.toLowerCase().replace(/\.$/, "");
  return SUPPORTED_HOSTS.some((domain) => host === domain || host.endsWith(`.${domain}`));
}

function supportedUrl(candidate: string): string | null {
  try {
    const parsed = new URL(candidate);
    if (parsed.protocol !== "https:" && parsed.protocol !== "http:") return null;
    if (parsed.username || parsed.password) return null;
    if (parsed.port && parsed.port !== "80" && parsed.port !== "443") return null;
    if (!isSupportedHost(parsed.hostname)) return null;
    return parsed.protocol === "http:" ? candidate.replace(/^http:/i, "https:") : candidate;
  } catch {
    return null;
  }
}

const BARE_LINK = /^(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?:\/[A-Za-z0-9\-._~:/?#[\]@!$&'()*+,;=%]*)?$/;

/** Every supported video link inside pasted text, in order and without repeats. */
export function findSupportedVideoLinks(text: string, limit = 40): string[] {
  const cleaned = String(text ?? "").replace(/[​﻿]/g, "").trim();
  const found: string[] = [];
  if (!cleaned) return found;
  const add = (candidate: string) => {
    const link = supportedUrl(candidate.replace(TRAILING_PUNCTUATION, ""));
    if (link && !found.includes(link) && found.length < limit) found.push(link);
  };
  for (const token of cleaned.split(/\s+/)) {
    const withScheme = token.match(URL_PATTERN);
    if (withScheme) {
      for (const candidate of withScheme) add(candidate);
    } else {
      const bare = token.replace(TRAILING_PUNCTUATION, "");
      if (BARE_LINK.test(bare)) add(`https://${bare}`);
    }
  }
  return found;
}

/** First supported video link inside pasted text, or null. */
export function findSupportedVideoLink(text: string): string | null {
  return findSupportedVideoLinks(text, 1)[0] ?? null;
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function formatClock(seconds: number | null | undefined): string {
  if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds < 0) return "";
  const total = Math.round(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = total % 60;
  const pad = (value: number) => String(value).padStart(2, "0");
  return hours > 0 ? `${hours}:${pad(minutes)}:${pad(rest)}` : `${minutes}:${pad(rest)}`;
}
