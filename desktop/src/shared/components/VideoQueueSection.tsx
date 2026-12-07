import { ArrowRight, Ban, RotateCcw, Trash2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import { formatDateTime, request } from "../api/client";
import { usePolling } from "../hooks/usePolling";
import { useI18n } from "../i18n";
import type { Job } from "../types";
import {
  CaptionEditDialog,
  failedPlatforms,
  isRetryWaiting,
  jobLabel,
  jobTone,
  orderQueueRows,
  partialFailure,
  processingPillText,
  QueueCaptionCell,
  queueGroup,
  QueueVideoCell,
  scheduledPillText,
  TERMINAL_STATUSES,
  uploadingPlatforms,
  useNow,
  VideoPlayerDialog,
  videoUrl,
} from "./JobCells";
import { EmptyState, PlatformMarks, Section, SkeletonRows, StatusPill } from "./Common";
import { ProfileAvatar, useProfileDirectory } from "./ProfileAvatar";
import "./video-queue.css";

export type QueueFilter = "all" | "processing" | "success" | "failed";

type VideoQueueSectionProps = {
  onChanged?: () => void | Promise<unknown>;
  maxRows?: number;
  showFilters?: boolean;
  showReset?: boolean;
  filter?: QueueFilter;
  onFilterChange?: (filter: QueueFilter) => void;
  onViewAll?: () => void;
  hidePublishCenter?: boolean;
  /** Replaces "Hàng đợi video". */
  title?: string;
  /** Only jobs of these Profiles are listed (and counted). */
  profileFilter?: (profileId: string) => boolean;
  /** Extra buttons in the header, before the reset button. */
  extraActions?: ReactNode;
};

export default function VideoQueueSection({
  onChanged,
  maxRows = Number.POSITIVE_INFINITY,
  showFilters = false,
  showReset = true,
  filter: controlledFilter,
  onFilterChange,
  onViewAll,
  hidePublishCenter = false,
  title,
  profileFilter,
  extraActions,
}: VideoQueueSectionProps) {
  const { l } = useI18n();
  const directory = useProfileDirectory();
  const jobs = usePolling<{ jobs: Job[]; total: number }>(
    hidePublishCenter ? "/api/jobs?limit=500&exclude_batches=true" : "/api/jobs?limit=500",
    3000,
  );
  const [busyAction, setBusyAction] = useState("");
  const [error, setError] = useState("");
  const [playing, setPlaying] = useState<Job | null>(null);
  const now = useNow();
  const [editing, setEditing] = useState<Job | null>(null);
  const [localFilter, setLocalFilter] = useState<QueueFilter>("all");
  const activeFilter = controlledFilter ?? localFilter;

  const scopedJobs = (jobs.data?.jobs || []).filter((job) => !profileFilter || profileFilter(job.profile_id));
  const totalJobs = profileFilter ? scopedJobs.length : jobs.data?.total || 0;
  let waitingCount = 0;
  const queueRows = orderQueueRows(scopedJobs).map((job, index) => ({
    job,
    ordinal: index + 1,
    waitingPosition: queueGroup(job) === "waiting" ? ++waitingCount : 0,
  }));
  const filteredRows = queueRows.filter(({ job }) => {
    if (activeFilter === "failed") return job.status.startsWith("failed");
    if (activeFilter === "success") return job.status === "completed";
    if (activeFilter === "processing") return !job.status.startsWith("failed") && !TERMINAL_STATUSES.has(job.status);
    return true;
  });
  const visibleRows = filteredRows.slice(0, maxRows);

  function changeFilter(nextFilter: QueueFilter) {
    setLocalFilter(nextFilter);
    onFilterChange?.(nextFilter);
  }

  async function refreshAfterChange() {
    await jobs.refresh();
    await onChanged?.();
  }

  async function act(action: "retry" | "cancel", job: Job) {
    setBusyAction(`job-${job.profile_id}-${job.video_id}-${action}`);
    setError("");
    try {
      await request(`/api/jobs/${action}`, {
        method: "POST",
        body: { profile_id: job.profile_id, video_id: job.video_id },
      });
      await refreshAfterChange();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusyAction("");
    }
  }

  async function openVideo(job: Job) {
    const url = videoUrl(job);
    if (!url) return;
    setError("");
    try {
      if (!window.dyna?.openExternal)
        throw new Error(
          l(
            "Ứng dụng cần được mở lại để dùng nút Xem video.",
            "Restart the app to use View video.",
            "请重启应用后使用查看视频按钮。",
          ),
        );
      await window.dyna.openExternal(url);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    }
  }

  async function resetQueue() {
    if (
      !totalJobs ||
      !window.confirm(
        l(
          `Reset toàn bộ ${totalJobs} video trong hàng đợi? File video gốc sẽ được giữ nguyên.`,
          `Reset all ${totalJobs} videos in the queue? Original video files will be kept.`,
          `重置队列中的全部 ${totalJobs} 个视频？原始视频文件将保留。`,
        ),
      )
    )
      return;
    setBusyAction("queue-reset");
    setError("");
    try {
      await request("/api/jobs/reset", { method: "POST" });
      await refreshAfterChange();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusyAction("");
    }
  }

  const action = (
    <div className="queue-section-actions">
      {extraActions}
      {onViewAll && (
        <button className="small-button primary" onClick={onViewAll}>
          {l("Sang tab Theo dõi", "Open Tracking", "前往跟踪")}
          <ArrowRight size={14} />
        </button>
      )}
      {showReset && (
        <button
          className="small-button danger queue-reset-button"
          disabled={!totalJobs || Boolean(busyAction)}
          onClick={() => void resetQueue()}
          title={
            !totalJobs
              ? l("Hàng đợi đang trống", "The queue is empty", "队列为空")
              : l("Xóa sạch toàn bộ hàng đợi", "Clear the entire queue", "清空整个队列")
          }
        >
          <Trash2 size={14} />
          {busyAction === "queue-reset"
            ? l("Đang reset...", "Resetting...", "正在重置...")
            : !totalJobs
              ? l("Hàng đợi trống", "Queue empty", "队列为空")
              : l("Reset hàng đợi", "Reset queue", "重置队列")}
        </button>
      )}
    </div>
  );

  return (
    <Section
      title={`${title || l("Hàng đợi video", "Video queue", "视频队列")}${jobs.data ? ` · ${activeFilter === "all" ? totalJobs : filteredRows.length}` : ""}`}
      action={action}
    >
      {error && <div className="action-error">{error}</div>}
      {showFilters && (
        <div className="queue-filter-bar">
          {(["all", "processing", "success", "failed"] as QueueFilter[]).map((item) => (
            <button
              key={item}
              className={`queue-filter-${item} ${activeFilter === item ? "active" : ""}`}
              onClick={() => changeFilter(item)}
            >
              {item === "all"
                ? l("Tất cả", "All", "全部")
                : item === "processing"
                  ? l("Đang xử lý", "Processing", "处理中")
                  : item === "success"
                    ? l("Thành công", "Successful", "成功")
                    : l("Thất bại", "Failed", "失败")}
            </button>
          ))}
          <span>
            {Number.isFinite(maxRows)
              ? l(
                  `Hiển thị ${maxRows} video gần nhất`,
                  `Showing the ${maxRows} most recent videos`,
                  `显示最近 ${maxRows} 个视频`,
                )
              : l("Hiển thị toàn bộ hàng đợi", "Showing the full queue", "显示完整队列")}
          </span>
        </div>
      )}
      {jobs.loading && !jobs.data ? (
        <SkeletonRows />
      ) : jobs.error && !jobs.data ? (
        <EmptyState error message={jobs.error} />
      ) : !visibleRows.length ? (
        <EmptyState
          message={
            activeFilter === "all"
              ? l("Chưa có video trong hàng đợi", "No videos in the queue", "队列中没有视频")
              : l("Không có video phù hợp bộ lọc", "No videos match this filter", "没有符合筛选条件的视频")
          }
        />
      ) : (
        <div className="table-wrap queue-table">
          <table>
            <thead>
              <tr>
                <th className="queue-index-column">STT</th>
                <th>{l("Hồ sơ", "Profile", "配置文件")}</th>
                <th>Video</th>
                <th>{l("Mô tả", "Caption", "文案")}</th>
                <th>{l("Nền tảng", "Platforms", "平台")}</th>
                <th>{l("Trạng thái", "Status", "状态")}</th>
                <th>{l("Cập nhật", "Updated", "更新时间")}</th>
                <th>{l("Thao tác", "Actions", "操作")}</th>
              </tr>
            </thead>
            <tbody>
              {visibleRows.map(({ job, ordinal, waitingPosition }) => (
                <tr key={`${job.profile_id}:${job.video_id}`}>
                  <td className="queue-index-column">{ordinal}</td>
                  <td>
                    <span className="profile-chip">
                      <ProfileAvatar id={job.profile_id} name={directory[job.profile_id]?.name} avatar={directory[job.profile_id]?.avatar} size={20} />
                      P{job.profile_id}
                    </span>
                  </td>
                  <td>
                    <div className="queue-video-cell">
                      {job.media_available || videoUrl(job) ? (
                        <QueueVideoCell
                          job={job}
                          onPlay={() => setPlaying(job)}
                          onOpenLink={() => void openVideo(job)}
                        />
                      ) : (
                        <span>—</span>
                      )}
                    </div>
                  </td>
                  <td className="queue-caption-column">
                    <QueueCaptionCell job={job} onEdit={() => setEditing(job)} />
                  </td>
                  <td>
                    <div
                      title={
                        isRetryWaiting(job)
                          ? l(
                              "Kết quả của lần đăng trước. Lần đăng lại chưa bắt đầu.",
                              "Results of the previous attempt. The retry has not started yet.",
                              "上次发布的结果。重试尚未开始。",
                            )
                          : undefined
                      }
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
                      />
                    </div>
                  </td>
                  <td title={job.scheduled_at ? formatDateTime(job.scheduled_at) : undefined}>
                    <StatusPill
                      text={
                        job.status === "scheduled" && job.scheduled_at
                          ? scheduledPillText(job, now, l)
                          : job.status === "processing"
                            ? processingPillText(job, l)
                            : jobLabel(job.status, l, waitingPosition, partialFailure(job), isRetryWaiting(job))
                      }
                      tone={jobTone(job.status, Boolean(partialFailure(job)))}
                    />
                  </td>
                  <td>{formatDateTime(job.updated_at)}</td>
                  <td>
                    <div className="row-actions">
                      {job.status.startsWith("failed") && (
                        <button
                          className="small-button"
                          disabled={Boolean(busyAction)}
                          onClick={() => void act("retry", job)}
                        >
                          <RotateCcw size={14} />
                          {l("Thử lại", "Retry", "重试")}
                        </button>
                      )}
                      {(!job.active || job.status === "uploading" || job.status === "processing") &&
                        !["completed", "cancelled", "ignored"].includes(job.status) && (
                          <button
                            className="small-button danger"
                            disabled={Boolean(busyAction)}
                            onClick={() => void act("cancel", job)}
                          >
                            <Ban size={14} />
                            {l("Hủy", "Cancel", "取消")}
                          </button>
                        )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && <CaptionEditDialog job={editing} onClose={() => setEditing(null)} onSaved={refreshAfterChange} />}
      {playing && (
        <VideoPlayerDialog job={playing} onClose={() => setPlaying(null)} onOpenLink={() => void openVideo(playing)} />
      )}
    </Section>
  );
}
