import {
  AlertCircle,
  Ban,
  CalendarClock,
  CalendarRange,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock3,
  FileVideo,
  Link2,
  Plus,
  Smartphone,
  Upload,
  Layers3,
  Pencil,
  RefreshCw,
  RotateCcw,
  Send,
  Square,
  Trash2,
  WandSparkles,
} from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { LocalVideoThumb } from "./LocalVideoThumb";
import { PublishDropZone } from "./PublishDropZone";
import { TargetMatrix } from "./TargetMatrix";
import { useFileDrop } from "./ingest/useFileDrop";
import { MobileUploadDialog } from "./ingest/MobileUploadDialog";
import { VideoLinkDialog } from "./ingest/VideoLinkDialog";
import "./ingest/ingest.css";
import { formatDateTime } from "../../shared/api/client";
import { EmptyState, PlatformMarks, Section, SkeletonRows, StatusPill } from "../../shared/components/Common";
import { DateField, DateTimeField, TimeField } from "../../shared/components/DateTimeFields";
import { ProfileOpenButton } from "../../shared/components/ProfileOpenButton";
import {
  CaptionEditDialog,
  failedPlatforms,
  isRetryWaiting,
  formatCountdown,
  friendlyJobError,
  isScheduleEditable,
  scheduledPillText,
  scheduleSummary,
  ScheduleEditDialog,
  useNow,
  jobLabel,
  jobTone,
  orderQueueRows,
  partialFailure,
  QueueCaptionCell,
  QueueVideoCell,
  uploadingPlatforms,
  VideoPlayerDialog,
} from "../../shared/components/JobCells";
import {
  directoryName,
  fileName,
  localDateValue,
  minimumScheduleValue,
  sourceFileName,
} from "./utils";
import { usePublishCenter } from "./hooks/usePublishCenter";
import "./publishing.css";
import type { Job } from "../../shared/types";

type JobBatch = {
  key: string;
  name: string;
  jobs: Job[];
};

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
    groups.set(key, {
      key,
      name: String(job.batch_name || "").trim(),
      jobs: [job],
    });
  }
  return [...groups.values()];
}

export default function PublishCenterPage() {
  const [ingest, setIngest] = useState<"phone" | "link" | null>(null);
  const {
    l,
    profiles,
    jobs,
    items,
    setItems,
    targets,
    scheduleStartDate,
    setScheduleStartDate,
    videosPerDay,
    setVideosPerDay,
    dayInterval,
    setDayInterval,
    scheduleTimes,
    setScheduleTimes,
    scheduleMode,
    setScheduleMode,
    randomStartTime,
    setRandomStartTime,
    randomEndTime,
    setRandomEndTime,
    batchName,
    setBatchName,
    submitting,
    aiGenerating,
    aiCaptionProgress,
    busyJob,
    message,
    error,
    selectedTargets,
    missingCaptionCount,
    invalidScheduleCount,
    canSubmit,
    chooseFiles,
    addFilePaths,
    addDroppedFiles,
    upload,
    updateItem,
    generateAiCaptions,
    applyAutoSchedule,
    clearAllSchedules,
    toggleProfile,
    togglePlatform,
    publish,
    jobAction,
    resetQueue,
  } = usePublishCenter();
  const { dragging, handlers: dropHandlers } = useFileDrop((files) => void addDroppedFiles(files));
  const [tool, setTool] = useState<"ai" | "schedule" | null>(null);
  const [aiPrompt, setAiPrompt] = useState("");
  const [collapsedBatches, setCollapsedBatches] = useState<Record<string, boolean>>({});
  const [queueFilter, setQueueFilter] = useState<QueueFilter>("all");
  const [queueQuery, setQueueQuery] = useState("");
  const [playing, setPlaying] = useState<Job | null>(null);
  const [editing, setEditing] = useState<Job | null>(null);
  const [rescheduling, setRescheduling] = useState<Job | null>(null);
  const now = useNow();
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
          const haystack = `${job.caption || ""} ${job.profile_id} ${profileNames[job.profile_id] || ""} ${job.video_id} ${sourceFileName(job)} ${batch.name}`.toLowerCase();
          return haystack.includes(query);
        }),
      }))
      .filter((batch) => batch.jobs.length > 0);
  }, [jobBatches, queueFilter, queueQuery, profileNames]);

  function toggleBatch(key: string) {
    setCollapsedBatches((current) => ({ ...current, [key]: !current[key] }));
  }

  const platformCount = selectedTargets.reduce((sum, target) => sum + target.platforms.length, 0);
  const jobCount = items.length * selectedTargets.length;
  const checks: Array<{ ok: boolean; text: string }> = [
    { ok: items.length > 0, text: `${l("Video", "Videos", "视频")}: ${items.length}` },
    {
      ok: Boolean(batchName.trim()),
      text: batchName.trim() ? `${l("Tên lô", "Batch", "批次")}: ${batchName.trim()}` : l("Chưa đặt tên lô", "Batch is unnamed", "批次未命名"),
    },
    {
      ok: missingCaptionCount === 0 && items.length > 0,
      text: missingCaptionCount
        ? l(`Thiếu mô tả: ${missingCaptionCount} video`, `Missing captions: ${missingCaptionCount}`, `缺少文案：${missingCaptionCount} 个`)
        : l("Mô tả đầy đủ", "Captions complete", "文案完整"),
    },
    {
      ok: invalidScheduleCount === 0,
      text: invalidScheduleCount
        ? l(`Lịch lỗi hoặc quá gần: ${invalidScheduleCount}`, `Invalid or too-soon schedules: ${invalidScheduleCount}`, `排期无效或过近：${invalidScheduleCount}`)
        : l("Lịch hợp lệ", "Schedules valid", "排期有效"),
    },
    {
      ok: selectedTargets.length > 0,
      text: selectedTargets.length
        ? `${l("Đích đăng", "Targets", "发布目标")}: ${selectedTargets.length} ${l("hồ sơ", "Profiles", "配置文件")} · ${platformCount} ${l("nền tảng", "platforms", "平台")}`
        : l("Chưa chọn hồ sơ/nền tảng", "No Profile/platform selected", "未选择配置文件/平台"),
    },
  ];
  const toolButton = (key: "ai" | "schedule", icon: ReactNode, label: string, title: string) => (
    <button
      className={`pc-tool ${tool === key ? "active" : ""}`}
      disabled={aiGenerating || !items.length}
      onClick={() => setTool((current) => (current === key ? null : key))}
      title={title}
    >
      {icon}
      {label}
    </button>
  );

  return (
    <div className="page-stack publish-page">
      <section
        className="pc-composer"
        {...dropHandlers}
        onKeyDown={(event) => {
          if (event.ctrlKey && event.key === "Enter" && canSubmit) {
            event.preventDefault();
            void publish();
          }
        }}
      >
        {(error || message) && (
          <div className={`pc-result pc-banner ${error ? "error" : "success"}`} role="status">
            {error ? <AlertCircle size={13} /> : <CheckCircle2 size={13} />}
            <span>{error || message}</span>
          </div>
        )}

        {!items.length && (
          <PublishDropZone
            dragging={dragging}
            upload={upload}
            onPick={() => void chooseFiles()}
            onPhone={() => setIngest("phone")}
            onLink={() => setIngest("link")}
          />
        )}

        {items.length > 0 && (
          <>
        <header className="pc-toolbar">
          <button className="pc-add" disabled={Boolean(upload)} onClick={() => void chooseFiles()}>
            <Plus size={14} />
            {l("Thêm video", "Add videos", "添加视频")}
          </button>
          <button className="pc-add secondary" onClick={() => setIngest("phone")}>
            <Smartphone size={14} />
            {l("Từ điện thoại", "From phone", "从手机")}
          </button>
          <button className="pc-add secondary" onClick={() => setIngest("link")}>
            <Link2 size={14} />
            {l("Từ link", "From link", "从链接")}
          </button>
          {items.length > 0 && (
            <div className="pc-tools">
              {toolButton(
                "ai",
                <WandSparkles size={13} />,
                l("Mô tả AI", "AI captions", "AI 文案"),
                l("Tạo lại mô tả hàng loạt bằng AI", "Rewrite captions in bulk with AI", "用 AI 批量改写文案"),
              )}
              {toolButton(
                "schedule",
                <CalendarRange size={13} />,
                l("Chia lịch", "Auto-schedule", "自动排期"),
                l("Chia lịch hàng loạt theo thứ tự bên dưới", "Schedule all videos in table order", "按表格顺序批量排期"),
              )}
            </div>
          )}
          <span className="pc-spacer" />
          {upload && (
            <span className="pc-upload-note">
              <RefreshCw size={12} className="spin" />
              {l("Đang nạp", "Receiving", "正在接收")} {Math.min(upload.done + 1, upload.total)}/{upload.total} · {Math.round(upload.fraction * 100)}%
            </span>
          )}
          <span className="pc-count">
            {items.length} video{selectedTargets.length ? ` × ${selectedTargets.length} ${l("hồ sơ", "profiles", "配置文件")} = ${jobCount} ${l("tác vụ", "jobs", "任务")}` : ""}
          </span>
          {items.length > 0 && (
            <button
              className="pc-clear"
              disabled={!items.length || aiGenerating}
              onClick={() => setItems([])}
              title={l("Bỏ toàn bộ video khỏi danh sách", "Remove every video from the list", "移除列表中的所有视频")}
            >
              <Trash2 size={13} />
              {l("Xóa hết", "Clear", "清空")}
            </button>
          )}
        </header>

        {tool === "ai" && (
          <div className="pc-panel">
            <label>
              <span>{l("Prompt cho AI", "Instructions for AI", "给 AI 的提示词")}</span>
              <textarea
                autoFocus
                rows={2}
                maxLength={4000}
                value={aiPrompt}
                placeholder={l(
                  "Ví dụ: viết lại gây tò mò, giữ hashtag chính, thêm tối đa 3 hashtag phù hợp...",
                  "Example: rewrite with a curious tone, keep key hashtags, add at most 3 relevant ones...",
                  "例如：改写得引人好奇，保留主要标签，最多添加 3 个相关标签...",
                )}
                onChange={(event) => setAiPrompt(event.target.value)}
              />
            </label>
            <div className="pc-panel-actions">
              <small>
                {aiGenerating
                  ? l(
                      `Đang tạo ${aiCaptionProgress.completed}/${aiCaptionProgress.total} · lỗi ${aiCaptionProgress.failed}`,
                      `Generating ${aiCaptionProgress.completed}/${aiCaptionProgress.total} · ${aiCaptionProgress.failed} failed`,
                      `正在生成 ${aiCaptionProgress.completed}/${aiCaptionProgress.total} · ${aiCaptionProgress.failed} 个失败`,
                    )
                  : l("Tối đa 3 video song song; video lỗi giữ mô tả cũ.", "Up to 3 videos in parallel; failed ones keep their caption.", "最多 3 个并行；失败的保留原文案。")}
              </small>
              <button className="small-button" disabled={aiGenerating} onClick={() => setTool(null)}>
                {l("Đóng", "Close", "关闭")}
              </button>
              <button
                className="small-button primary"
                disabled={aiGenerating || !aiPrompt.trim()}
                onClick={() => void generateAiCaptions(aiPrompt)}
              >
                {aiGenerating ? <RefreshCw size={13} className="spin" /> : <WandSparkles size={13} />}
                {aiGenerating ? l("Đang chạy...", "Running...", "运行中...") : l("Chạy", "Run", "运行")}
              </button>
            </div>
          </div>
        )}

        {tool === "schedule" && (
          <div className="pc-panel pc-schedule">
            <label>
              <span>{l("Ngày bắt đầu", "Start date", "开始日期")}</span>
              <DateField
                min={localDateValue(new Date())}
                value={scheduleStartDate}
                onChange={setScheduleStartDate}
              />
            </label>
            <label>
              <span>{l("Tần suất", "Frequency", "频率")}</span>
              <select
                value={dayInterval > 1 ? `every:${dayInterval}` : `daily:${videosPerDay}`}
                onChange={(event) => {
                  const [kind, amount] = event.target.value.split(":");
                  const value = Number(amount) || 1;
                  setVideosPerDay(kind === "daily" ? value : 1);
                  setDayInterval(kind === "every" ? value : 1);
                }}
              >
                <optgroup label={l("Mỗi ngày", "Every day", "每天")}>
                  {[1, 2, 3, 4, 5, 6, 8, 10].map((count) => (
                    <option key={`daily-${count}`} value={`daily:${count}`}>
                      {l(`${count} video/ngày`, `${count} video${count > 1 ? "s" : ""}/day`, `${count} 个视频/天`)}
                    </option>
                  ))}
                </optgroup>
                <optgroup label={l("Cách nhiều ngày", "Every few days", "隔几天")}>
                  {[2, 3, 4, 5, 6, 7, 10, 14, 30].map((days) => (
                    <option key={`every-${days}`} value={`every:${days}`}>
                      {l(`Cứ ${days} ngày 1 video`, `1 video every ${days} days`, `每 ${days} 天 1 个视频`)}
                    </option>
                  ))}
                </optgroup>
              </select>
            </label>
            <label>
              <span>{l("Kiểu giờ", "Time mode", "时间方式")}</span>
              <select value={scheduleMode} onChange={(event) => setScheduleMode(event.target.value as "fixed" | "random")}>
                <option value="fixed">{l("Giờ cố định", "Fixed times", "固定时间")}</option>
                <option value="random">{l("Ngẫu nhiên trong khoảng", "Random in range", "范围内随机")}</option>
              </select>
            </label>
            {scheduleMode === "fixed" ? (
              <label className="pc-wide">
                <span>{l(`Các giờ đăng (≥ ${videosPerDay}, cách nhau dấu phẩy)`, `Times (≥ ${videosPerDay}, comma separated)`, `发布时间（至少 ${videosPerDay} 个，逗号分隔）`)}</span>
                <input
                  type="text"
                  value={scheduleTimes}
                  placeholder="09:00, 13:30, 19:00"
                  onChange={(event) => setScheduleTimes(event.target.value)}
                />
              </label>
            ) : (
              <>
                <label>
                  <span>{l("Từ", "From", "从")}</span>
                  <TimeField value={randomStartTime} onChange={setRandomStartTime} />
                </label>
                <label>
                  <span>{l("Đến", "To", "至")}</span>
                  <TimeField value={randomEndTime} onChange={setRandomEndTime} />
                </label>
              </>
            )}
            <div className="pc-panel-actions">
              {items.some((item) => item.scheduled_at) && (
                <button className="small-button" onClick={clearAllSchedules}>
                  {l("Xóa lịch", "Clear schedules", "清除排期")}
                </button>
              )}
              <button className="small-button" onClick={() => setTool(null)}>
                {l("Đóng", "Close", "关闭")}
              </button>
              <button className="small-button primary" onClick={applyAutoSchedule}>
                <WandSparkles size={13} />
                {l(`Chia lịch ${items.length} video`, `Schedule ${items.length} videos`, `为 ${items.length} 个视频排期`)}
              </button>
            </div>
          </div>
        )}

        <div className="pc-body">
          <div className="pc-items table-wrap">
            <table className="pc-table">
              <thead>
                <tr>
                  <th className="pc-col-index">#</th>
                  <th className="pc-col-file">{l("Video", "Video", "视频")}</th>
                  <th>{l("Mô tả", "Caption", "文案")}</th>
                  <th className="pc-col-time">{l("Giờ đăng", "Publish time", "发布时间")}</th>
                  <th className="pc-col-act" />
                </tr>
              </thead>
              <tbody>
                {items.map((item, index) => (
                  <tr key={item.file_path}>
                    <td className="pc-col-index mono">{index + 1}</td>
                    <td className="pc-col-file">
                      <div className="pc-file" title={item.source_url || item.file_path}>
                        <LocalVideoThumb path={item.file_path} />
                        <span>
                          <strong className="mono">{fileName(item.file_path)}</strong>
                        </span>
                      </div>
                    </td>
                    <td>
                      <textarea
                        className="pc-caption"
                        value={item.caption}
                        maxLength={10000}
                        rows={2}
                        placeholder={l("Mô tả...", "Caption...", "文案...")}
                        onChange={(event) => updateItem(item.file_path, { caption: event.target.value })}
                      />
                    </td>
                    <td className="pc-col-time">
                      <div className="pc-time-cell">
                        <div className="pc-mode" role="radiogroup" aria-label={l("Giờ đăng", "Publish time", "发布时间")}>
                          <button
                            type="button"
                            role="radio"
                            aria-checked={!item.scheduled_at}
                            className={!item.scheduled_at ? "active" : ""}
                            onClick={() => updateItem(item.file_path, { scheduled_at: "" })}
                          >
                            {l("Đăng ngay", "Now", "立即")}
                          </button>
                          <button
                            type="button"
                            role="radio"
                            aria-checked={Boolean(item.scheduled_at)}
                            className={item.scheduled_at ? "active" : ""}
                            onClick={() => {
                              if (!item.scheduled_at) updateItem(item.file_path, { scheduled_at: minimumScheduleValue() });
                            }}
                          >
                            {l("Hẹn giờ", "Schedule", "定时")}
                          </button>
                        </div>
                        {item.scheduled_at && (
                          <DateTimeField
                            min={minimumScheduleValue()}
                            value={item.scheduled_at}
                            onChange={(next) => updateItem(item.file_path, { scheduled_at: next })}
                          />
                        )}
                      </div>
                    </td>
                    <td className="pc-col-act">
                      <button
                        className="icon-button danger"
                        onClick={() => setItems((current) => current.filter((entry) => entry.file_path !== item.file_path))}
                        title={l("Bỏ video", "Remove video", "移除视频")}
                      >
                        <Trash2 size={13} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <aside className="pc-targets">
            <h3>{l("Đích đăng", "Targets", "发布目标")}</h3>
            <p className="pc-note">
              {l("Chọn hồ sơ và nền tảng sẽ đăng video lên.", "Choose the profiles and platforms to publish to.", "选择要发布到的配置文件和平台。")}
            </p>
            <TargetMatrix profiles={profiles} targets={targets} toggleProfile={toggleProfile} togglePlatform={togglePlatform} />

            <button className="primary-button pc-submit" disabled={!canSubmit} onClick={() => void publish()}>
              <Send size={14} />
              {submitting
                ? l("Đang tạo tác vụ...", "Creating jobs...", "正在创建任务...")
                : l("Tạo tác vụ đăng", "Create jobs", "创建任务")}
              <kbd>Ctrl+↵</kbd>
            </button>
          </aside>
        </div>
          </>
        )}

        {dragging && items.length > 0 && (
          <div className="pc-drop-overlay" aria-hidden="true">
            <Upload size={30} />
            {l("Thả video để thêm vào danh sách", "Drop to add the videos", "松开以添加视频")}
          </div>
        )}
      </section>

      <section className="pq">
        <header className="pq-toolbar">
          <strong className="pq-title">{l("Hàng đợi", "Queue", "队列")}</strong>
          <span className="pq-count mono">
            {jobs.data?.total ?? 0} {l("tác vụ", "jobs", "任务")}
          </span>
          <div className="pq-filters" role="tablist">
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
          <input
            className="pq-search"
            value={queueQuery}
            placeholder={l("Lọc: mô tả, hồ sơ, video...", "Filter: caption, profile, video...", "筛选：文案、配置文件、视频...")}
            onChange={(event) => setQueueQuery(event.target.value)}
          />
          <span className="pc-spacer" />
          <button
            className="pc-clear"
            disabled={!jobs.data?.total || Boolean(busyJob)}
            onClick={() => void resetQueue()}
            title={
              !jobs.data?.total
                ? l("Hàng đợi đang trống", "The queue is empty", "队列为空")
                : l("Xóa sạch toàn bộ hàng đợi Trung tâm đăng", "Clear the entire Publish Center queue", "清空整个发布中心队列")
            }
          >
            <Trash2 size={13} />
            {busyJob === "queue-reset" ? l("Đang reset...", "Resetting...", "正在重置...") : l("Reset", "Reset", "重置")}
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
          <EmptyState message={l("Không có tác vụ khớp bộ lọc.", "No jobs match the filter.", "没有符合筛选的任务。")} />
        ) : (
          <div className="table-wrap pq-wrap">
            <table className="pq-table">
              <thead>
                <tr>
                  <th className="pq-c-index">#</th>
                  <th className="pq-c-video">Video</th>
                  <th className="pq-c-profile">{l("Hồ sơ", "Profile", "配置文件")}</th>
                  <th>{l("Mô tả", "Caption", "文案")}</th>
                  <th className="pq-c-plat">{l("Nền tảng", "Platforms", "平台")}</th>
                  <th className="pq-c-status">{l("Trạng thái", "Status", "状态")}</th>
                  <th className="pq-c-time">{l("Lịch", "Schedule", "排期")}</th>
                  <th className="pq-c-act">{l("Thao tác", "Actions", "操作")}</th>
                </tr>
              </thead>
              {visibleBatches.map((batch, batchIndex) => {
                const firstRowNumber = visibleBatches.slice(0, batchIndex).reduce((sum, earlier) => sum + earlier.jobs.length, 0);
                const total = batch.jobs.length;
                const completedCount = batch.jobs.filter((job) => job.status === "completed").length;
                const failedCount = batch.jobs.filter((job) => job.status.startsWith("failed")).length;
                const activeCount = batch.jobs.filter((job) => job.active).length;
                const uniqueVideos = new Set(batch.jobs.map((job) => job.video_id)).size;
                const summaryStatus =
                  completedCount === total
                    ? "completed"
                    : failedCount
                      ? "failed"
                      : activeCount
                        ? "uploading"
                        : batch.jobs.some((job) => job.status === "scheduled")
                          ? "scheduled"
                          : batch.jobs[0]?.status || "detected";
                const fallbackName = l(`Video riêng ${batchIndex + 1}`, `Single video ${batchIndex + 1}`, `单个视频 ${batchIndex + 1}`);
                return (
                  <tbody key={batch.key}>
                    {orderQueueRows(batch.jobs).map((job, rowIndex) => {
                        const retryKey = `${job.profile_id}:${job.video_id}:retry`;
                        const cancelKey = `${job.profile_id}:${job.video_id}:cancel`;
                        return (
                          <tr key={`${job.profile_id}:${job.video_id}`} className={`pq-row ${jobBucket(job)}`}>
                            <td className="pq-c-index mono">{firstRowNumber + rowIndex + 1}</td>
                            <td className="pq-c-video">
                              <div className="queue-video-cell" title={sourceFileName(job)}>
                                {job.media_available ? (
                                  <QueueVideoCell job={job} onPlay={() => setPlaying(job)} onOpenLink={() => undefined} />
                                ) : (
                                  <span className="publish-video-file mono" title={sourceFileName(job)}>
                                    <FileVideo size={13} />
                                    {sourceFileName(job)}
                                  </span>
                                )}
                              </div>
                            </td>
                            <td className="pq-c-profile">
                              <ProfileOpenButton id={job.profile_id} name={profileNames[job.profile_id]} avatar={profileAvatars[job.profile_id]} />
                            </td>
                            <td className="pq-c-caption">
                              <QueueCaptionCell job={job} onEdit={() => setEditing(job)} />
                            </td>
                            <td className="pq-c-plat">
                              <div
                                className={`queue-platform-status ${isRetryWaiting(job) ? "previous-attempt " : ""}${uploadingPlatforms(job)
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
                            <td className="pq-c-status" title={job.last_error || undefined}>
                              <StatusPill
                                text={
                                  job.status === "scheduled" && job.scheduled_at
                                    ? scheduledPillText(job, now, l)
                                    : jobLabel(job.status, l, 0, partialFailure(job), isRetryWaiting(job))
                                }
                                tone={jobTone(job.status, Boolean(partialFailure(job)))}
                              />
                              {job.last_error && !/^Đăng thất bại:/.test(job.last_error) && (
                                <small className="pq-error">{friendlyJobError(job.last_error, l)}</small>
                              )}
                            </td>
                            <td className="pq-c-time mono">
                              {isScheduleEditable(job) ? (
                                <button
                                  className="queue-schedule-cell editable"
                                  onClick={() => setRescheduling(job)}
                                  title={l("Bấm để sửa lịch đăng", "Click to edit the publish time", "点击修改发布时间")}
                                >
                                  {job.scheduled_at ? formatDateTime(job.scheduled_at) : l("Ngay", "Now", "立即")}
                                  <Pencil size={11} />
                                </button>
                              ) : job.scheduled_at ? (
                                formatDateTime(job.scheduled_at)
                              ) : (
                                l("Ngay", "Now", "立即")
                              )}
                            </td>
                            <td className="pq-c-act">
                              <div className="row-actions">
                                {(job.status.startsWith("failed") || job.status === "cancelled") && (
                                  <button
                                    className="small-button"
                                    disabled={busyJob === retryKey}
                                    onClick={() => void jobAction("retry", job)}
                                  >
                                    <RotateCcw size={12} />
                                    {l("Thử lại", "Retry", "重试")}
                                  </button>
                                )}
                                {job.active && ["uploading", "processing"].includes(job.status) && (
                                  <button
                                    className="small-button danger"
                                    disabled={busyJob === cancelKey}
                                    title={l(
                                      "Ngừng các nền tảng chưa đăng. Nền tảng đã đăng xong được giữ nguyên.",
                                      "Stops the platforms not published yet. Platforms already done are kept.",
                                      "停止尚未发布的平台，已发布的平台保持不变。",
                                    )}
                                    onClick={() => void jobAction("cancel", job)}
                                  >
                                    <Square size={12} />
                                    {l("Dừng", "Stop", "停止")}
                                  </button>
                                )}
                                {/* A failed job has nothing left to cancel: Retry or Delete. */}
                                {!job.active && !job.status.startsWith("failed") && !["completed", "cancelled", "ignored"].includes(job.status) && (
                                  <button
                                    className="small-button danger"
                                    disabled={busyJob === cancelKey}
                                    onClick={() => void jobAction("cancel", job)}
                                  >
                                    <Ban size={12} />
                                    {l("Hủy", "Cancel", "取消")}
                                  </button>
                                )}
                                {!(job.active && ["uploading", "processing"].includes(job.status)) && (
                                  <button
                                    className="small-button danger"
                                    disabled={busyJob === `${job.profile_id}:${job.video_id}:delete`}
                                    onClick={() => void jobAction("delete", job)}
                                    title={l("Xóa khỏi hàng đợi", "Remove from the queue", "从队列中删除")}
                                  >
                                    <Trash2 size={12} />
                                    {l("Xóa", "Delete", "删除")}
                                  </button>
                                )}
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                  </tbody>
                );
              })}
            </table>
          </div>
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
      {ingest === "phone" && (
        <MobileUploadDialog onClose={() => setIngest(null)} onImport={async (record) => addFilePaths([record.path])} />
      )}
      {ingest === "link" && (
        <VideoLinkDialog onClose={() => setIngest(null)} onImport={async (record) => addFilePaths([record.path])} />
      )}
    </div>
  );
}
