import { AlertCircle, CheckCircle2, Clock3, FileVideo, Search, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { formatDateTime } from "../../shared/api/client";
import { EmptyState, PlatformMarks, SkeletonRows } from "../../shared/components/Common";
import {
  CaptionEditDialog,
  failedPlatforms,
  formatCountdown,
  friendlyJobError,
  isRetryWaiting,
  orderQueueRows,
  QueueCaptionCell,
  QueueVideoCell,
  ScheduleEditDialog,
  scheduleSummary,
  uploadingPlatforms,
  useNow,
  VideoPlayerDialog,
} from "../../shared/components/JobCells";
import { ProfileOpenButton } from "../../shared/components/ProfileOpenButton";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import type { Job, PublisherProfile } from "../../shared/types";
import { usePublishQueue } from "./hooks/usePublishQueue";
import { QueueRowActions } from "./QueueRowActions";
import { QueueTable } from "./QueueTable";
import { publishedAt, sourceFileName } from "./utils";
import "./publishing.css";

type JobBatch = { key: string; name: string; jobs: Job[] };
type QueueFilter = "all" | "active" | "scheduled" | "done" | "failed";

function jobBucket(job: Job): "active" | "scheduled" | "done" | "failed" | "other" {
  if (job.status.startsWith("failed")) return "failed";
  if (job.status === "completed") return "done";
  if (job.active || ["uploading", "processing"].includes(job.status)) return "active";
  if (job.status === "scheduled") return "scheduled";
  return "other";
}

function groupJobsByBatch(jobs: Job[]): JobBatch[] {
  const groups = new Map<string, JobBatch>();
  for (const job of jobs) {
    const batchId = String(job.batch_id || "").trim();
    const key = batchId || `legacy:${job.profile_id}:${job.video_id}`;
    const existing = groups.get(key);
    if (existing) {
      existing.jobs.push(job);
      continue;
    }
    groups.set(key, { key, name: String(job.batch_name || "").trim(), jobs: [job] });
  }
  return [...groups.values()];
}

/** The Queue tab: every publish job, with its status, schedule and actions. */
export default function QueuePage() {
  const { l, locale } = useI18n();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  // Good news goes away by itself; an error stays until the next action.
  useEffect(() => {
    if (!message) return;
    const timer = window.setTimeout(() => setMessage(""), 6000);
    return () => window.clearTimeout(timer);
  }, [message]);
  const { jobs, busyJob, deletePending, deleteErrorFor, jobAction, resetQueue, removePost } = usePublishQueue({
    l,
    setMessage,
    setError,
  });
  const profiles = usePolling<{ profiles: PublisherProfile[] }>("/api/publisher/profiles", 10_000);
  const [queueFilter, setQueueFilter] = useState<QueueFilter>("all");
  const [queueQuery, setQueueQuery] = useState("");
  const [playing, setPlaying] = useState<Job | null>(null);
  const [editing, setEditing] = useState<Job | null>(null);
  const [rescheduling, setRescheduling] = useState<Job | null>(null);
  const now = useNow();

  const completedTimeFormat = useMemo(() => ({
    clock: new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }),
    date: new Intl.DateTimeFormat(locale, { day: "2-digit", month: "2-digit", year: "numeric" }),
  }), [locale]);

  const scheduleNote = useMemo(() => {
    const summary = scheduleSummary(jobs.data?.jobs || [], now);
    if (!summary.scheduled) return "";
    const parts: string[] = [];
    if (summary.overdue) {
      parts.push(
        l(
          `${summary.overdue} video đã quá giờ hẹn, Relay sẽ đăng ngay khi tài khoản sẵn sàng.`,
          `${summary.overdue} videos are past their time; Relay publishes them as soon as the accounts are ready.`,
          `${summary.overdue} 个视频已过预定时间，账户就绪后 Relay 会立即发布。`,
        ),
      );
    }
    if (summary.next) {
      parts.push(
        l(
          `Video kế tiếp đăng lúc ${formatDateTime(summary.next)} (còn ${formatCountdown(summary.next, now, l)}).`,
          `Next video publishes at ${formatDateTime(summary.next)} (in ${formatCountdown(summary.next, now, l)}).`,
          `下一个视频发布于 ${formatDateTime(summary.next)}（还有 ${formatCountdown(summary.next, now, l)}）。`,
        ),
      );
    }
    parts.push(
      l(
        'Relay phải đang mở vào giờ đó. Đóng cửa sổ vẫn chạy ngầm ở khay hệ thống; chỉ chọn "Thoát hoàn toàn" mới dừng.',
        'Relay must be running then. Closing the window keeps it running in the tray; only "Quit completely" stops it.',
        "届时 Relay 必须保持运行。关闭窗口仍会在托盘后台运行，只有选择“完全退出”才会停止。",
      ),
    );
    return parts.join(" ");
  }, [jobs.data?.jobs, now, l]);

  const profileAvatars = useMemo(
    () => Object.fromEntries((profiles.data?.profiles || []).map((profile) => [profile.id, profile.avatar || ""])),
    [profiles.data?.profiles],
  );
  const profileNames = useMemo(
    () => Object.fromEntries((profiles.data?.profiles || []).map((profile) => [profile.id, profile.name])),
    [profiles.data?.profiles],
  );
  const jobBatches = useMemo(() => groupJobsByBatch(jobs.data?.jobs || []), [jobs.data?.jobs]);
  const queueCounts = useMemo(() => {
    const counts: Record<QueueFilter, number> = { all: 0, active: 0, scheduled: 0, done: 0, failed: 0 };
    for (const job of jobs.data?.jobs || []) {
      counts.all += 1;
      const bucket = jobBucket(job);
      if (bucket !== "other") counts[bucket] += 1;
    }
    return counts;
  }, [jobs.data?.jobs]);
  const visibleBatches = useMemo(() => {
    const query = queueQuery.trim().toLowerCase();
    return jobBatches
      .map((batch) => ({
        ...batch,
        jobs: batch.jobs.filter((job) => {
          if (queueFilter !== "all" && jobBucket(job) !== queueFilter) return false;
          if (!query) return true;
          const haystack =
            `${job.caption || ""} ${job.profile_id} ${profileNames[job.profile_id] || ""} ${job.video_id} ${sourceFileName(job)} ${batch.name}`.toLowerCase();
          return haystack.includes(query);
        }),
      }))
      .filter((batch) => batch.jobs.length > 0);
  }, [jobBatches, queueFilter, queueQuery, profileNames]);

  return (
    <div className="page-stack publish-page">
      {error && (
        <div className="pc-result pc-banner error" role="alert">
          <AlertCircle size={13} />
          <span>{error}</span>
        </div>
      )}
      {message && !error && (
        <div className="pc-result pc-banner success" role="status">
          <CheckCircle2 size={13} />
          <span>{message}</span>
        </div>
      )}
      <section className="pq">
        <header className="pq-toolbar">
          <div className="pq-heading">
            <h2 className="pq-title">{l("Hàng đợi", "Queue", "队列")}</h2>
            <span className="pq-count mono">
              {jobs.data?.total ?? 0} {l("bài", "jobs", "任务")}
            </span>
          </div>
          <div className="pq-filters" role="tablist" aria-label={l("Trạng thái bài đăng", "Post status", "发布状态")}>
            {(
              [
                ["all", l("Tất cả", "All", "全部")],
                ["active", l("Đang chạy", "Active", "进行中")],
                ["scheduled", l("Hẹn giờ", "Scheduled", "定时")],
                ["done", l("Xong", "Done", "完成")],
                ["failed", l("Lỗi", "Failed", "失败")],
              ] as Array<[QueueFilter, string]>
            ).map(([key, label]) => (
              <button
                key={key}
                role="tab"
                aria-selected={queueFilter === key}
                className={`${queueFilter === key ? "active" : ""} ${key === "failed" && queueCounts.failed ? "has-errors" : ""}`}
                onClick={() => setQueueFilter(key)}
              >
                {label}
                <b className="mono">{queueCounts[key]}</b>
              </button>
            ))}
          </div>
          <label className="pq-search-field">
            <Search size={15} aria-hidden="true" />
            <input
              className="pq-search"
              type="search"
              value={queueQuery}
              aria-label={l("Tìm trong hàng đợi", "Search the queue", "搜索队列")}
              placeholder={l("Mô tả, hồ sơ, video…", "Caption, profile, video…", "文案、配置文件、视频…")}
              onChange={(event) => setQueueQuery(event.target.value)}
            />
          </label>
          <button
            className="pc-clear"
            disabled={!jobs.data?.total || Boolean(busyJob) || deletePending}
            onClick={() => void resetQueue()}
            title={
              !jobs.data?.total
                ? l("Hàng đợi đang trống", "The queue is empty", "队列为空")
                : l(
                    "Xóa sạch toàn bộ hàng đợi Trung tâm đăng",
                    "Clear the entire Publish Center queue",
                    "清空整个发布中心队列",
                  )
            }
          >
            <Trash2 size={13} />
            {busyJob === "queue-reset"
              ? l("Đang xóa…", "Clearing…", "正在清空…")
              : l("Xóa hàng đợi", "Clear queue", "清空队列")}
          </button>
        </header>

        {scheduleNote && (
          <div className="pq-note" role="status">
            <Clock3 size={13} />
            <span>{scheduleNote}</span>
          </div>
        )}

        {jobs.loading && !jobs.data ? (
          <SkeletonRows />
        ) : jobs.error && !jobs.data ? (
          <EmptyState error message={jobs.error} />
        ) : !jobs.data?.jobs.length ? (
          <EmptyState message={l("Hàng đợi trống.", "The queue is empty.", "队列为空。")} />
        ) : !visibleBatches.length ? (
          <EmptyState
            message={l("Không có bài nào khớp bộ lọc.", "No jobs match the filter.", "没有符合筛选的任务。")}
          />
        ) : (
          <QueueTable>
            {visibleBatches.map((batch, batchIndex) => {
              const firstRowNumber = visibleBatches
                .slice(0, batchIndex)
                .reduce((sum, earlier) => sum + earlier.jobs.length, 0);
              return (
                <tbody key={batch.key}>
                  {orderQueueRows(batch.jobs).map((job, rowIndex) => {
                    const completedAt = publishedAt(job);
                    const completedTime = Date.parse(completedAt ?? "");
                    const deleteError = deleteErrorFor(job);
                    return (
                      <tr key={`${job.profile_id}:${job.video_id}`} className={`pq-row ${jobBucket(job)}`}>
                        <td className="pq-c-index mono">{firstRowNumber + rowIndex + 1}</td>
                        <td className="pq-c-video">
                          <div className="queue-video-cell" title={sourceFileName(job)}>
                            {job.media_available && window.dyna?.jobMediaUrl ? (
                              <QueueVideoCell job={job} onPlay={() => setPlaying(job)} onOpenLink={() => undefined} />
                            ) : (
                              <span
                                className="pq-video-placeholder"
                                aria-label={l("Không có bản xem trước", "Preview unavailable", "无法预览")}
                              >
                                <FileVideo size={16} aria-hidden="true" />
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="pq-c-profile">
                          <ProfileOpenButton
                            id={job.profile_id}
                            name={profileNames[job.profile_id]}
                            avatar={profileAvatars[job.profile_id]}
                          />
                        </td>
                        <td className="pq-c-caption">
                          <QueueCaptionCell job={job} onEdit={() => setEditing(job)} />
                          {job.status === "scheduled" && job.scheduled_at && (
                            <div className={`pq-hold${job.last_error ? " moved" : ""}`}>
                              <Clock3 size={11} aria-hidden="true" />
                              <span>
                                <b>{l("Đăng lúc", "Posts at", "发布时间")} {formatDateTime(job.scheduled_at)}</b>
                                {job.last_error && ` · ${friendlyJobError(job.last_error, l)}`}
                              </span>
                            </div>
                          )}
                        </td>
                        <td className="pq-c-plat" title={job.last_error ? friendlyJobError(job.last_error, l) : undefined}>
                          <div
                            className={`queue-platform-status ${isRetryWaiting(job) ? "previous-attempt " : ""}${uploadingPlatforms(
                              job,
                            )
                              .map((platform) => `uploading-${platform}`)
                              .join(" ")}`}
                          >
                            <PlatformMarks
                              platforms={job.enabled_platforms || []}
                              failedPlatforms={failedPlatforms(job)}
                              results={job.platforms || {}}
                              onlyEnabled
                              onRemove={(platform) => void removePost(job, platform)}
                            />
                          </div>
                        </td>
                        <td className="pq-c-time mono">
                          {Number.isFinite(completedTime) ? (
                            <time className="pq-completed-time" dateTime={completedAt}>
                              <strong>{completedTimeFormat.clock.format(completedTime)}</strong>
                              <span>{completedTimeFormat.date.format(completedTime)}</span>
                            </time>
                          ) : "—"}
                        </td>
                        <td className="pq-c-act">
                          <QueueRowActions
                            job={job}
                            busyJob={busyJob}
                            onAction={(action) => void jobAction(action, job)}
                          />
                          {deleteError && <small className="pq-error" role="alert">{deleteError}</small>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              );
            })}
          </QueueTable>
        )}
      </section>

      {editing && (
        <CaptionEditDialog
          job={editing}
          onClose={() => setEditing(null)}
          onSaved={async () => void (await jobs.refresh())}
        />
      )}
      {rescheduling && (
        <ScheduleEditDialog
          job={rescheduling}
          onClose={() => setRescheduling(null)}
          onSaved={async () => void (await jobs.refresh())}
        />
      )}
      {playing && (
        <VideoPlayerDialog job={playing} onClose={() => setPlaying(null)} onOpenLink={() => setPlaying(null)} />
      )}
    </div>
  );
}
