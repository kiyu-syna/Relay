import { request } from "../../../shared/api/client";

export interface VideoLinkInfo {
  url: string;
  source: string;
  title: string;
  uploader: string;
  duration: number | null;
  thumbnail: string;
  is_live: boolean;
  session_required?: boolean;
  /** How many videos the post has (Threads); more than one becomes a line for each video. */
  videos?: number;
}

export type VideoLinkJobStatus = "queued" | "downloading" | "processing" | "completed" | "failed" | "cancelled";

export interface VideoLinkFile extends MobileUploadRecord {
  title: string;
  hasAudio: boolean;
}

export interface VideoLinkJob {
  id: string;
  status: VideoLinkJobStatus;
  progress: number;
  source: string;
  url: string;
  downloaded_bytes: number;
  total_bytes: number;
  speed: number;
  error: string;
  error_code?: string;
  save_dir?: string;
  file: VideoLinkFile | null;
}

export function inspectVideoLink(url: string): Promise<VideoLinkInfo> {
  return request<VideoLinkInfo>("/api/media-download/inspect", { method: "POST", body: { url }, timeoutMs: 90_000 });
}

export function startVideoLinkDownload(url: string, saveDir = "", fileName = ""): Promise<VideoLinkJob> {
  return request<VideoLinkJob>("/api/media-download/jobs", { method: "POST", body: { url, save_dir: saveDir, file_name: fileName }, timeoutMs: 15_000 });
}

/** The folder downloads go to when none was chosen. */
export function getDefaultDownloadFolder(): Promise<{ folder: string }> {
  return request<{ folder: string }>("/api/media-download/folder", { timeoutMs: 15_000 });
}

export function getVideoLinkJob(id: string): Promise<VideoLinkJob> {
  return request<VideoLinkJob>(`/api/media-download/jobs/${encodeURIComponent(id)}`, { timeoutMs: 15_000 });
}

export function cancelVideoLinkJob(id: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(`/api/media-download/jobs/${encodeURIComponent(id)}/cancel`, { method: "POST", timeoutMs: 15_000 });
}

/** Whether a pasted link is a Threads one (those need the signed-in Threads profile of Dyna Sub's app). */
export function isThreadsLink(url: string): boolean {
  try {
    const host = new URL(url).hostname.toLowerCase().replace(/\.$/, "");
    return ["threads.com", "threads.net"].some((domain) => host === domain || host.endsWith(`.${domain}`));
  } catch {
    return false;
  }
}

export type ThreadsSessionResult = { ready: true } | { ready: false; reason: "login" | "failed" };

/** Relay has no Threads sign-in window of its own, so a Threads link cannot get a session here. */
export async function ensureThreadsSession(): Promise<ThreadsSessionResult> {
  return { ready: false, reason: "failed" };
}

export function cleanErrorMessage(reason: unknown): string {
  return reason instanceof Error ? reason.message : String(reason ?? "");
}


export interface MobileUploadRecord {
  id: string;
  name: string;
  mime: string;
  bytes: number;
  path: string;
  createdAt: number;
}

export interface MobileUploadSession {
  id: string;
  urls: string[];
  expiresAt: number;
  files: MobileUploadRecord[];
}

async function sessionRequest(path: string, init?: RequestInit): Promise<MobileUploadSession> {
  const method = (init?.method ?? 'GET') as 'GET' | 'POST' | 'DELETE';
  return request<MobileUploadSession>(`/api/mobile-upload${path}`, {
    method,
    timeoutMs: method === 'DELETE' ? 30_000 : 10_000,
  });
}

export function createMobileUploadSession(locale: string): Promise<MobileUploadSession> {
  return sessionRequest(`/sessions?locale=${locale}`, { method: 'POST' });
}

export function getMobileUploadSession(id: string): Promise<MobileUploadSession> {
  return sessionRequest(`/sessions/${encodeURIComponent(id)}`);
}

export function closeMobileUploadSession(id: string): Promise<MobileUploadSession> {
  return sessionRequest(`/sessions/${encodeURIComponent(id)}`, { method: 'DELETE' });
}
