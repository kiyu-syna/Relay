import { DateTimeField } from "./DateTimeFields";
import { ExternalLink, Pencil, Play, X } from "lucide-react";
import { useEffect, useState } from "react";
import { formatDateTime, request } from "../api/client";
import { useI18n } from "../i18n";
import type { Job, PlatformKey } from "../types";

export const PLATFORM_KEYS: PlatformKey[] = ["tiktok", "youtube", "facebook", "x", "instagram", "threads"];
export const TERMINAL_STATUSES = new Set(["completed", "cancelled", "ignored"]);
export const RUNNING_STATUSES = new Set(["uploading", "downloading", "processing"]);

export type QueueGroup = "running" | "waiting" | "scheduled" | "finished";

export function queueGroup(job: Pick<Job, "status">): QueueGroup {
  if (RUNNING_STATUSES.has(job.status)) return "running";
  if (job.status === "scheduled" || job.status === "unscheduled") return "scheduled";
  if (job.status.startsWith("failed") || TERMINAL_STATUSES.has(job.status)) return "finished";
  return "waiting";
}

/** Running, waiting in queue order, scheduled by time, then finished (newest first). */
export function orderQueueRows<T extends Pick<Job, "status" | "updated_at" | "scheduled_at">>(jobs: T[]): T[] {
  const rank: Record<QueueGroup, number> = { running: 0, waiting: 1, scheduled: 2, finished: 3 };
  return [...jobs].sort((a, b) => {
    const groupA = queueGroup(a);
    const groupB = queueGroup(b);
    if (groupA !== groupB) return rank[groupA] - rank[groupB];
    const byScheduled = groupA === "scheduled";
    // Videos without a time go after the ones with a time.
    const noTime = "￿";
    const timeA = String((byScheduled ? a.scheduled_at || noTime : a.updated_at) || "");
    const timeB = String((byScheduled ? b.scheduled_at || noTime : b.updated_at) || "");
    if (timeA === timeB) return 0;
    const older = timeA < timeB ? -1 : 1;
    return groupA === "waiting" || groupA === "scheduled" ? older : -older;
  });
}

export function failedPlatforms(job: Job): PlatformKey[] {
  if (!job.status.startsWith("failed")) return [];
  return PLATFORM_KEYS.filter((platform) => job.platforms?.[platform]?.status === "failed");
}

export const PLATFORM_NAMES: Record<PlatformKey, string> = {
  tiktok: "TikTok",
  youtube: "YouTube",
  facebook: "Facebook",
  x: "X",
  instagram: "Instagram",
  threads: "Threads",
};

/** A failed upload where some platform did publish: only the others need attention. */
export function partialFailure(job: Pick<Job, "status" | "platforms" | "enabled_platforms">) {
  if (job.status !== "failed_upload") return null;
  const enabled = (job.enabled_platforms || []).filter((platform) => PLATFORM_KEYS.includes(platform));
  const failed = enabled.filter((platform) => job.platforms?.[platform]?.status === "failed");
  const published = enabled.filter((platform) => job.platforms?.[platform]?.status === "success");
  if (!failed.length || !published.length) return null;
  return { failed, total: enabled.length };
}

/** Waiting to be published again: some platform already has a result from the last attempt. */
export function isRetryWaiting(job: Pick<Job, "status" | "platforms">) {
  if (queueGroup(job) !== "waiting") return false;
  return Object.values(job.platforms || {}).some((platform) =>
    ["success", "failed", "skipped"].includes(String(platform?.status || "")),
  );
}

/**
 * Short, readable text for a job error: no Windows error codes or full file paths.
 * The full error stays in the tooltip.
 */
export function friendlyJobError(error: string | undefined, l: (vi: string, en: string, zh: string) => string) {
  const text = String(error || "").trim();
  if (!text) return "";
  if (/WinError 5|Access is denied|PermissionError/i.test(text)) {
    return /video_jobs\.json/i.test(text)
      ? l(
          "Không lưu được trạng thái (file đang bị khóa). Bấm Thử lại.",
          "Could not save the job state (the file was locked). Click Retry.",
          "无法保存任务状态（文件被锁定），请点击重试。",
        )
      : l("Không có quyền truy cập file. Bấm Thử lại.", "File access was denied. Click Retry.", "文件访问被拒绝，请点击重试。");
  }
  return text
    .replace(/^\[WinError \d+\]\s*/i, "")
    .replace(/'?[A-Za-z]:\\[^']*?\\([^\\']+)'?/g, "$1");
}

/** Re-renders now and then so countdowns stay current. */
export function useNow(intervalMs = 30_000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(timer);
  }, [intervalMs]);
  return now;
}

/** "1 ngày 20 giờ", "5 giờ 12 phút", "12 phút" until a scheduled time. */
export function formatCountdown(
  target: string | undefined,
  now: number,
  l: (vi: string, en: string, zh: string) => string,
) {
  const time = target ? new Date(target).getTime() : Number.NaN;
  if (Number.isNaN(time)) return "";
  const minutes = Math.floor((time - now) / 60_000);
  if (minutes <= 0) return l("sắp đến giờ", "starting soon", "即将开始");
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor((minutes % 1440) / 60);
  const rest = minutes % 60;
  if (days > 0) {
    return hours
      ? l(`${days} ngày ${hours} giờ`, `${days}d ${hours}h`, `${days}天${hours}小时`)
      : l(`${days} ngày`, `${days}d`, `${days}天`);
  }
  if (hours > 0) {
    return rest
      ? l(`${hours} giờ ${rest} phút`, `${hours}h ${rest}m`, `${hours}小时${rest}分`)
      : l(`${hours} giờ`, `${hours}h`, `${hours}小时`);
  }
  return l(`${rest} phút`, `${rest}m`, `${rest}分`);
}

/** Next scheduled time and how many scheduled videos are already past due. */
export function scheduleSummary(jobs: Array<Pick<Job, "status" | "scheduled_at" | "active">>, now: number) {
  const times = jobs
    .filter((job) => job.status === "scheduled" && !job.active && job.scheduled_at)
    .map((job) => new Date(job.scheduled_at as string).getTime())
    .filter((time) => !Number.isNaN(time));
  const overdue = times.filter((time) => time <= now).length;
  const upcoming = times.filter((time) => time > now).sort((a, b) => a - b);
  return {
    scheduled: times.length,
    overdue,
    next: upcoming.length ? new Date(upcoming[0]).toISOString() : "",
  };
}

/** Text of the status pill of a scheduled video: "Hẹn giờ · Còn 1 ngày 20 giờ". */
export function scheduledPillText(
  job: Pick<Job, "scheduled_at">,
  now: number,
  l: (vi: string, en: string, zh: string) => string,
) {
  const countdown = formatCountdown(job.scheduled_at, now, l);
  const base = l("Hẹn giờ", "Scheduled", "已定时");
  return countdown ? `${base} · ${l("Còn", "In", "还有")} ${countdown}` : base;
}

/** Local value for <input type="datetime-local">. */
export function toLocalInputValue(date: Date) {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}

export function isScheduleEditable(job: Pick<Job, "status" | "active">) {
  return !job.active && (job.status === "scheduled" || job.status === "unscheduled" || job.status.startsWith("failed"));
}

export function ScheduleEditDialog({ job, onClose, onSaved }: { job: Job; onClose(): void; onSaved(): Promise<void> }) {
  const { l } = useI18n();
  const minimum = toLocalInputValue(new Date(Date.now() + 2 * 60_000));
  const [value, setValue] = useState(
    job.scheduled_at && new Date(job.scheduled_at).getTime() > Date.now() + 2 * 60_000
      ? toLocalInputValue(new Date(job.scheduled_at))
      : minimum,
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  async function save() {
    setSaving(true);
    setError("");
    try {
      await request("/api/publisher/jobs/schedule", {
        method: "POST",
        body: {
          profile_id: job.profile_id,
          video_id: job.video_id,
          scheduled_at: new Date(value).toISOString(),
        },
      });
      await onSaved();
      onClose();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      setSaving(false);
    }
  }
  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="caption-edit-dialog schedule-edit-dialog"
        role="dialog"
        aria-modal="true"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header>
          <strong>{l("Sửa lịch đăng", "Edit publish time", "修改发布时间")}</strong>
          <button className="icon-button" onClick={onClose} title={l("Đóng", "Close", "关闭")}>
            <X size={18} />
          </button>
        </header>
        <label className="schedule-edit-field">
          <span>{l("Đăng vào lúc", "Publish at", "发布时间")}</span>
          <DateTimeField value={value} min={minimum} onChange={setValue} />
        </label>
        <p className="caption-edit-note">
          {l(
            "Relay phải đang mở vào giờ này thì mới tự đăng.",
            "Relay must be open at this time to publish automatically.",
            "此时 Relay 需处于运行状态才能自动发布。",
          )}
        </p>
        {error && <div className="action-error">{error}</div>}
        <footer>
          <button className="small-button" onClick={onClose} disabled={saving}>
            {l("Hủy", "Cancel", "取消")}
          </button>
          <button
            className="small-button primary"
            onClick={() => void save()}
            disabled={saving || !value || value < minimum}
          >
            {saving ? l("Đang lưu...", "Saving...", "保存中...") : l("Lưu", "Save", "保存")}
          </button>
        </footer>
      </section>
    </div>
  );
}

export function isCaptionEditable(job: Pick<Job, "status" | "active">) {
  return !job.active && !RUNNING_STATUSES.has(job.status) && !TERMINAL_STATUSES.has(job.status);
}

export function uploadingPlatforms(job: Job): PlatformKey[] {
  return PLATFORM_KEYS.filter((platform) => job.platforms?.[platform]?.status === "uploading");
}

/** Sites whose saved share link is opened as it is. */
const SOURCE_HOSTS: Record<string, RegExp> = {
  youtube: /^https:\/\/(www\.)?youtube\.com\//i,
  facebook: /^https:\/\/(www\.)?facebook\.com\//i,
  instagram: /^https:\/\/(www\.)?instagram\.com\//i,
};

export function videoUrl(job: Job): string {
  const videoId = String(job.video_id || "").trim();
  const value = String(job.video?.share_url || "").trim();
  if (/^https?:\/\//i.test(value)) {
    const host = SOURCE_HOSTS[String(job.source_platform || "")];
    if (host && host.test(value)) return value;
    if (job.source_platform === "tiktok" && /tiktok\.com/i.test(value)) return value;
    if (
      job.source_platform !== "tiktok" &&
      (/\/video\//i.test(value) || /\/v\//i.test(value) || /v\.douyin\.com/i.test(value))
    )
      return value;
  }
  if (SOURCE_HOSTS[String(job.source_platform || "")] || !/^\d{8,}$/.test(videoId)) return "";
  return job.source_platform === "tiktok"
    ? `https://www.tiktok.com/video/${encodeURIComponent(videoId)}`
    : `https://www.douyin.com/video/${encodeURIComponent(videoId)}`;
}

export function jobTone(status: string, partial = false) {
  if (status === "completed") return "success" as const;
  if (status === "scheduled") return "info" as const;
  if (status === "unscheduled") return "neutral" as const;
  if (partial) return "warning" as const;
  if (status.startsWith("failed")) return "danger" as const;
  if (["uploading", "downloading", "processing"].includes(status)) return "info" as const;
  if (status === "cancelled") return "neutral" as const;
  return "warning" as const;
}

export function jobLabel(
  status: string,
  l: (vi: string, en: string, zh: string) => string,
  waitingPosition = 0,
  partial: ReturnType<typeof partialFailure> = null,
  retrying = false,
) {
  if (partial) {
    const names = partial.failed.map((platform) => PLATFORM_NAMES[platform]);
    return partial.failed.length === 1
      ? l(`Lỗi ${names[0]}`, `${names[0]} failed`, `${names[0]} 失败`)
      : l(
          `Lỗi ${partial.failed.length}/${partial.total} nền tảng`,
          `${partial.failed.length}/${partial.total} platforms failed`,
          `${partial.failed.length}/${partial.total} 个平台失败`,
        );
  }
  const retryLabel = retrying && status === "detected";
  const label =
    (
      {
        detected: retryLabel
          ? l("Chờ đăng lại", "Waiting to retry", "等待重试")
          : l("Chờ tới lượt", "Waiting for its turn", "排队等待"),
        scheduled: l("Hẹn giờ", "Scheduled", "已定时"),
        unscheduled: l("Chưa xếp lịch", "Unscheduled", "未排期"),
        caption_ready: l("Đã có mô tả", "Caption ready", "文案已就绪"),
        downloading: l("Đang tải", "Downloading", "正在下载"),
        downloaded: l("Đã tải", "Downloaded", "已下载"),
        uploading: l("Đang đăng", "Publishing", "正在发布"),
        waiting_verification: l("Chờ xác minh", "Awaiting verification", "等待验证"),
        processing: l("Đang xử lý video", "Processing video", "正在处理视频"),
        completed: l("Hoàn tất", "Completed", "已完成"),
        cancelled: l("Đã hủy", "Cancelled", "已取消"),
        ignored: l("Đã bỏ qua", "Ignored", "已忽略"),
        failed: l("Lỗi", "Failed", "失败"),
        failed_download: l("Lỗi tải", "Download failed", "下载失败"),
        failed_upload: l("Lỗi đăng", "Publish failed", "发布失败"),
        failed_processing: l("Lỗi xử lý", "Processing failed", "处理失败"),
      } as Record<string, string>
    )[status] || status;
  return waitingPosition > 0 ? `${label} · #${waitingPosition}` : label;
}

/** "Waiting for the processor" until DynaCut takes the video, then how far along it is. */
export function processingPillText(job: Pick<Job, "processing">, l: (vi: string, en: string, zh: string) => string) {
  const request = job.processing;
  if (!request || request.state === "queued") return l("Chờ xử lý video", "Waiting to be processed", "等待处理");
  const percent = Math.round(Number(request.progress) || 0);
  return percent > 0
    ? `${l("Đang xử lý video", "Processing video", "正在处理视频")} · ${percent}%`
    : l("Đang xử lý video", "Processing video", "正在处理视频");
}

export function useMediaUrl(job: Job, kind: "thumbnail" | "video", enabled: boolean) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    let cancelled = false;
    if (!enabled || !job.media_available || !window.dyna?.jobMediaUrl) {
      setUrl("");
      return;
    }
    window.dyna
      .jobMediaUrl(job.profile_id, job.video_id, kind)
      .then((next) => {
        if (!cancelled) setUrl(next);
      })
      .catch(() => {
        if (!cancelled) setUrl("");
      });
    return () => {
      cancelled = true;
    };
  }, [enabled, job.media_available, job.profile_id, job.video_id, kind]);
  return url;
}

export function VideoPlayerDialog({ job, onClose, onOpenLink }: { job: Job; onClose(): void; onOpenLink(): void }) {
  const { l } = useI18n();
  const src = useMediaUrl(job, "video", true);
  // The window takes the video's own shape, so there are no black bars around it.
  const [ratio, setRatio] = useState(16 / 9);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="video-player-dialog"
        role="dialog"
        aria-modal="true"
        style={{ width: `min(94vw, 1500px, calc((100vh - 160px) * ${ratio}))` }}
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header>
          <strong>{l("Xem video", "Watch video", "观看视频")}</strong>
          <div className="video-player-actions">
            <button className="small-button" onClick={onOpenLink}>
              <ExternalLink size={13} />
              {l("Mở link gốc", "Open source link", "打开原链接")}
            </button>
            <button className="icon-button" onClick={onClose} title={l("Đóng", "Close", "关闭")}>
              <X size={18} />
            </button>
          </div>
        </header>
        {src ? (
          <video
            src={src}
            controls
            autoPlay
            playsInline
            style={{ aspectRatio: String(ratio) }}
            onLoadedMetadata={(event) => {
              const { videoWidth, videoHeight } = event.currentTarget;
              if (videoWidth > 0 && videoHeight > 0) setRatio(videoWidth / videoHeight);
            }}
          />
        ) : (
          <div className="video-player-loading" />
        )}
      </section>
    </div>
  );
}

export function QueueCaptionCell({ job, onEdit }: { job: Job; onEdit(): void }) {
  const { l } = useI18n();
  const caption = String(job.caption || "").trim();
  const editable = isCaptionEditable(job);
  // A video that will not be published (skipped or cancelled) has no caption to wait for.
  const text = caption || (TERMINAL_STATUSES.has(job.status) ? "-" : l("Tự tạo khi đăng", "Generated when published", "发布时自动生成"));
  const fragments = caption ? caption.split(/(#[\p{L}\p{M}\p{N}_]+)/gu) : [text];
  const content = (
    <>
      <span className={caption ? "queue-caption-text" : "queue-caption-text queue-caption-empty"}>
        {fragments.map((fragment, index) =>
          index % 2 === 1 ? <span className="queue-caption-hashtag" key={index}>{fragment}</span> : fragment
        )}
      </span>
      {editable && <Pencil size={12} className="queue-caption-pencil" />}
    </>
  );
  if (!editable) return <div className="queue-caption-cell">{content}</div>;
  return (
    <button
      className="queue-caption-cell editable"
      onClick={onEdit}
      title={l("Bấm để sửa mô tả", "Click to edit the caption", "点击编辑文案")}
    >
      {content}
    </button>
  );
}

export function CaptionEditDialog({ job, onClose, onSaved }: { job: Job; onClose(): void; onSaved(): Promise<void> }) {
  const { l } = useI18n();
  const [value, setValue] = useState(String(job.caption || ""));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  async function save() {
    setSaving(true);
    setError("");
    try {
      await request("/api/jobs/caption", {
        method: "POST",
        body: { profile_id: job.profile_id, video_id: job.video_id, caption: value },
      });
      await onSaved();
      onClose();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      setSaving(false);
    }
  }
  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="caption-edit-dialog"
        role="dialog"
        aria-modal="true"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header>
          <strong>{l("Sửa mô tả video", "Edit video caption", "编辑视频文案")}</strong>
          <button className="icon-button" onClick={onClose} title={l("Đóng", "Close", "关闭")}>
            <X size={18} />
          </button>
        </header>
        <textarea
          value={value}
          maxLength={4000}
          autoFocus
          rows={7}
          placeholder={l(
            "Để trống: Relay sẽ tự tạo mô tả khi đăng.",
            "Leave empty: Relay generates a caption when publishing.",
            "留空：发布时由 Relay 自动生成文案。",
          )}
          onChange={(event) => setValue(event.target.value)}
        />
        {job.scheduled_at && (
          <p className="caption-edit-note">
            {l("Hẹn giờ đăng:", "Scheduled for:", "定时发布：")} {formatDateTime(job.scheduled_at)}
          </p>
        )}
        {error && <div className="action-error">{error}</div>}
        <footer>
          <span>{value.length}/4000</span>
          <div>
            <button className="small-button" onClick={onClose} disabled={saving}>
              {l("Hủy", "Cancel", "取消")}
            </button>
            <button className="small-button primary" onClick={() => void save()} disabled={saving}>
              {saving ? l("Đang lưu...", "Saving...", "保存中...") : l("Lưu", "Save", "保存")}
            </button>
          </div>
        </footer>
      </section>
    </div>
  );
}

export function QueueVideoCell({ job, onPlay, onOpenLink }: { job: Job; onPlay(): void; onOpenLink(): void }) {
  const { l } = useI18n();
  const cover = useMediaUrl(job, "thumbnail", true);
  const photos = job.image_paths?.length || 0;
  if (photos && job.media_available && window.dyna?.jobMediaUrl) {
    return (
      <span className="queue-thumb queue-thumb-photo" title={l(`Bài ${photos} ảnh`, `${photos} photos`, `${photos} 张图片`)}>
        {cover ? <img src={cover} alt="" loading="lazy" /> : <span className="queue-thumb-empty" />}
        {photos > 1 && <b>{photos}</b>}
      </span>
    );
  }
  if (photos) return <span className="queue-video-link">{l(`${photos} ảnh`, `${photos} photos`, `${photos} 张图片`)}</span>;
  if (!job.media_available || !window.dyna?.jobMediaUrl) {
    return (
      <button className="queue-video-link" onClick={onOpenLink}>
        <ExternalLink size={13} />
        {l("Xem video", "View video", "查看视频")}
      </button>
    );
  }
  return (
    <button className="queue-thumb" onClick={onPlay} title={l("Phát video", "Play video", "播放视频")}>
      {cover ? <img src={cover} alt="" loading="lazy" /> : <span className="queue-thumb-empty" />}
      <span className="queue-thumb-play">
        <Play size={14} fill="currentColor" />
      </span>
    </button>
  );
}
