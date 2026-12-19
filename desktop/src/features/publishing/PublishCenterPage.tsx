import {
  Hash,
  AlertCircle,
  CalendarRange,
  ChevronDown,
  ChevronRight,
  Clock3,
  FileVideo,
  Link2,
  Plus,
  Smartphone,
  Upload,
  Layers3,
  RefreshCw,
  Search,
  Send,
  Trash2,
  WandSparkles,
} from "lucide-react";
import { useEffect, useMemo, useState, type CSSProperties, type ReactNode } from "react";
import CaptionBox from "../discovery/CaptionBox";
import "../discovery/discovery.css";
import { CoverField } from "./CoverField";
import { InlineVideo, LocalVideoThumb } from "./LocalVideoThumb";
import { PublishDropZone } from "./PublishDropZone";
import { SchedulePicker } from "./SchedulePicker";
import { QueueTable } from "./QueueTable";
import { QueueRowActions } from "./QueueRowActions";
import { TargetPicker } from "./TargetPicker";
import { useFileDrop } from "./ingest/useFileDrop";
import { MobileUploadDialog } from "./ingest/MobileUploadDialog";
import { VideoLinkDialog } from "./ingest/VideoLinkDialog";
import "./ingest/ingest.css";
import { formatDateTime } from "../../shared/api/client";
import { EmptyState, PlatformMarks, Section, SkeletonRows } from "../../shared/components/Common";
import { DateField, DateTimeField, TimeField } from "../../shared/components/DateTimeFields";
import { PlatformLogo } from "../../shared/components/PlatformLogo";
import { ProfileOpenButton } from "../../shared/components/ProfileOpenButton";
import {
  CaptionEditDialog,
  failedPlatforms,
  isRetryWaiting,
  formatCountdown,
  friendlyJobError,
  scheduleSummary,
  ScheduleEditDialog,
  useNow,
  orderQueueRows,
  QueueCaptionCell,
  QueueVideoCell,
  uploadingPlatforms,
  VideoPlayerDialog,
} from "../../shared/components/JobCells";
import {
  CAPTION_LIMITS,
  captionLength,
  directoryName,
  fileName,
  hashtagCount,
  localDateValue,
  minimumScheduleValue,
  publishedAt,
  sourceFileName,
} from "./utils";
import { usePublishCenter } from "./hooks/usePublishCenter";
import "./publishing.css";
import type { Job, PlatformKey } from "../../shared/types";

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
  const [selectedPath, setSelectedPath] = useState("");
  // Width over height of the video in the preview; the phone takes this shape.
  const [previewRatio, setPreviewRatio] = useState(9 / 16);
  const {
    l,
    locale,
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
    deletePending,
    deleteErrorFor,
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
  const completedTimeFormat = useMemo(() => ({
    clock: new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }),
    date: new Intl.DateTimeFormat(locale, { day: "2-digit", month: "2-digit", year: "numeric" }),
  }), [locale]);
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
          const haystack =
            `${job.caption || ""} ${job.profile_id} ${profileNames[job.profile_id] || ""} ${job.video_id} ${sourceFileName(job)} ${batch.name}`.toLowerCase();
          return haystack.includes(query);
        }),
      }))
      .filter((batch) => batch.jobs.length > 0);
  }, [jobBatches, queueFilter, queueQuery, profileNames]);

  function toggleBatch(key: string) {
    setCollapsedBatches((current) => ({ ...current, [key]: !current[key] }));
  }

  const platformCount = selectedTargets.reduce((sum, target) => sum + target.platforms.length, 0);
  const publishLabel = submitting
    ? l("Đang gửi...", "Sending...", "发送中...")
    : items.length
      ? l(`Đăng ${items.length} video`, `Publish ${items.length} videos`, `发布 ${items.length} 个视频`)
      : l("Đăng", "Publish", "发布");
  const publishHint = selectedTargets.length
    ? l(
        `lên ${selectedTargets.length} hồ sơ · ${platformCount} nền tảng`,
        `to ${selectedTargets.length} profiles · ${platformCount} platforms`,
        `发布到 ${selectedTargets.length} 个配置文件 · ${platformCount} 个平台`,
      )
    : "";
  const current = items.find((item) => item.file_path === selectedPath) ?? items[0];
  const limitPlatforms = Array.from(new Set(selectedTargets.flatMap((target) => target.platforms))).filter(
    (platform) => CAPTION_LIMITS[platform],
  );
  const jobCount = items.length * selectedTargets.length;
  const checks: Array<{ ok: boolean; text: string }> = [
    { ok: items.length > 0, text: `${l("Video", "Videos", "视频")}: ${items.length}` },
    {
      ok: Boolean(batchName.trim()),
      text: batchName.trim()
        ? `${l("Tên lô", "Batch", "批次")}: ${batchName.trim()}`
        : l("Chưa đặt tên lô", "Batch is unnamed", "批次未命名"),
    },
    {
      ok: missingCaptionCount === 0 && items.length > 0,
      text: missingCaptionCount
        ? l(
            `Thiếu mô tả: ${missingCaptionCount} video`,
            `Missing captions: ${missingCaptionCount}`,
            `缺少文案：${missingCaptionCount} 个`,
          )
        : l("Mô tả đầy đủ", "Captions complete", "文案完整"),
    },
    {
      ok: invalidScheduleCount === 0,
      text: invalidScheduleCount
        ? l(
            `Lịch lỗi hoặc quá gần: ${invalidScheduleCount}`,
            `Invalid or too-soon schedules: ${invalidScheduleCount}`,
            `排期无效或过近：${invalidScheduleCount}`,
          )
        : l("Lịch hợp lệ", "Schedules valid", "排期有效"),
    },
    {
      ok: selectedTargets.length > 0,
      text: selectedTargets.length
        ? `${l("Đích đăng", "Targets", "发布目标")}: ${selectedTargets.length} ${l("hồ sơ", "Profiles", "配置文件")} · ${platformCount} ${l("nền tảng", "platforms", "平台")}`
        : l("Chưa chọn hồ sơ/nền tảng", "No Profile/platform selected", "未选择配置文件/平台"),
    },
  ];
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!event.ctrlKey || event.altKey || event.shiftKey || event.metaKey) return;
      if (event.key.toLowerCase() !== "i" || upload || ingest) return;
      event.preventDefault();
      void chooseFiles();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [chooseFiles, upload, ingest]);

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
        {error && (
          <div className="pc-result pc-banner error" role="alert">
            <AlertCircle size={13} />
            <span>{error}</span>
          </div>
        )}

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
                  : l(
                      "Tối đa 3 video song song; video lỗi giữ mô tả cũ.",
                      "Up to 3 videos in parallel; failed ones keep their caption.",
                      "最多 3 个并行；失败的保留原文案。",
                    )}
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
              <DateField min={localDateValue(new Date())} value={scheduleStartDate} onChange={setScheduleStartDate} />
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
              <select
                value={scheduleMode}
                onChange={(event) => setScheduleMode(event.target.value as "fixed" | "random")}
              >
                <option value="fixed">{l("Giờ cố định", "Fixed times", "固定时间")}</option>
                <option value="random">{l("Ngẫu nhiên trong khoảng", "Random in range", "范围内随机")}</option>
              </select>
            </label>
            {scheduleMode === "fixed" ? (
              <label className="pc-wide">
                <span>
                  {l(
                    `Các giờ đăng (≥ ${videosPerDay}, cách nhau dấu phẩy)`,
                    `Times (≥ ${videosPerDay}, comma separated)`,
                    `发布时间（至少 ${videosPerDay} 个，逗号分隔）`,
                  )}
                </span>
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
                {l(
                  `Chia lịch ${items.length} video`,
                  `Schedule ${items.length} videos`,
                  `为 ${items.length} 个视频排期`,
                )}
              </button>
            </div>
          </div>
        )}

        <div className={`pc-body${items.length ? "" : " empty"}`}>
          {!items.length && (
            <div className="pc-empty-left">
              <PublishDropZone
                dragging={dragging}
                upload={upload}
                onPick={() => void chooseFiles()}
                onPhone={() => setIngest("phone")}
                onLink={() => setIngest("link")}
              />
            </div>
          )}
          {items.length > 0 && current && (
            <>
              <div className="pc-editor">
                <div className="pc-list pc-left">
                  <div className="pc-list-tools">
                    <button className="pc-add" disabled={Boolean(upload)} onClick={() => void chooseFiles()}>
                      <Plus size={14} />
                      {l("Thêm video", "Add videos", "添加视频")}
                    </button>
                    <button
                      className="pc-add secondary"
                      onClick={() => setIngest("phone")}
                      title={l("Từ điện thoại", "From phone", "从手机")}
                    >
                      <Smartphone size={14} />
                    </button>
                    <button
                      className="pc-add secondary"
                      onClick={() => setIngest("link")}
                      title={l("Từ link", "From link", "从链接")}
                    >
                      <Link2 size={14} />
                    </button>
                    <button
                      className="pc-add secondary"
                      disabled={aiGenerating}
                      onClick={() => {
                        if (
                          window.confirm(
                            l(
                              `Xóa hết ${items.length} video khỏi danh sách đăng? File video gốc vẫn được giữ nguyên.`,
                              `Remove all ${items.length} videos from the publish list? The original video files are kept.`,
                              `从发布列表中移除全部 ${items.length} 个视频？原始视频文件将保留。`,
                            ),
                          )
                        )
                          setItems([]);
                      }}
                      title={l("Xóa hết video", "Clear all", "清空")}
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                  {upload && (
                    <span className="pc-upload-note">
                      <RefreshCw size={12} className="spin" />
                      {Math.min(upload.done + 1, upload.total)}/{upload.total} · {Math.round(upload.fraction * 100)}%
                    </span>
                  )}
                  <div role="listbox" aria-label={l("Danh sách video", "Videos", "视频列表")} className="pc-list-items">
                    {items.map((item, index) => (
                      <div
                        key={item.file_path}
                        role="option"
                        aria-selected={item.file_path === current.file_path}
                        tabIndex={0}
                        className={`pc-li ${item.file_path === current.file_path ? "active" : ""}`}
                        onClick={() => {
                          if (item.file_path === current.file_path) return;
                          setSelectedPath(item.file_path);
                          setPreviewRatio(9 / 16);
                        }}
                        onKeyDown={(event) => {
                          if (event.key === "Enter" || event.key === " ") setSelectedPath(item.file_path);
                        }}
                      >
                        <span className="pc-li-index mono">{index + 1}</span>
                        <LocalVideoThumb path={item.file_path} plain />
                        <span className="pc-li-text" title={item.source_url || item.file_path}>
                          <strong>{fileName(item.file_path)}</strong>
                          <small className={item.caption.trim() ? "" : "missing"}>
                            {item.caption.trim() || l("Chưa có mô tả", "No caption yet", "尚无文案")}
                          </small>
                          <em>
                            {item.scheduled_at ? formatDateTime(item.scheduled_at) : l("Đăng ngay", "Now", "立即")}
                          </em>
                        </span>
                        <button
                          className="icon-button danger"
                          onClick={(event) => {
                            event.stopPropagation();
                            setItems((currentItems) =>
                              currentItems.filter((entry) => entry.file_path !== item.file_path),
                            );
                          }}
                          title={l("Bỏ video", "Remove video", "移除视频")}
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
                <div className="pc-main">
                  <section className="pc-sec">
                    <h4>
                      {l("Chi tiết", "Details", "详情")}
                      <small title={current.source_url || current.file_path}>{fileName(current.file_path)}</small>
                    </h4>
                    <div className="pc-card2">
                      <div className="pc-field">
                        <span>{l("Mô tả", "Description", "文案")}</span>
                        <div className="pc-capbox">
                          <CaptionBox
                            value={current.caption}
                            original=""
                            textareaClass="pc-caption"
                            rows={3}
                            onChange={(caption) => updateItem(current.file_path, { caption })}
                            wrapEditor={(editor) => (
                              <div className="pc-desc">
                                {editor}
                          <div className="pc-desc-bar">
                            <button
                              type="button"
                              onClick={() =>
                                updateItem(current.file_path, {
                                  caption: `${current.caption}${current.caption && !/\s$/.test(current.caption) ? " " : ""}#`,
                                })
                              }
                            >
                              <Hash size={13} /> Hashtag
                            </button>
                            <span className="pc-spacer" />
                            {limitPlatforms.length > 0 ? (
                              <span className="pc-counters">
                                {limitPlatforms.map((platform) => {
                                  const limit = CAPTION_LIMITS[platform] as number;
                                  const used = captionLength(platform, current.caption);
                                  const tags = platform === "instagram" ? hashtagCount(current.caption) : 0;
                                  const over = used > limit || tags > 30;
                                  return (
                                    <span key={platform} className={over ? "over" : ""}>
                                      <PlatformLogo platform={platform as PlatformKey} size={12} />
                                      {used}/{limit}
                                      {platform === "instagram" && ` · #${tags}/30`}
                                    </span>
                                  );
                                })}
                              </span>
                            ) : (
                              <span className="pc-counters">
                                <span>{Array.from(current.caption).length}/10000</span>
                              </span>
                            )}
                          </div>
                              </div>
                            )}
                          />
                        </div>
                      </div>
                      <div className="pc-field">
                        <span>{l("Ảnh bìa", "Cover", "封面")}</span>
                        <CoverField
                          value={current.cover_path || ""}
                          onChange={(next) => updateItem(current.file_path, { cover_path: next })}
                        />
                      </div>
                    </div>
                  </section>

                  <section className="pc-sec">
                    <h4>{l("Đăng lên", "Publish to", "发布到")}</h4>
                    <div className="pc-card2">
                      <div className="pc-field">
                        <TargetPicker profiles={profiles} targets={targets} toggleProfile={toggleProfile} togglePlatform={togglePlatform} />
                      </div>
                      <div className="pc-field">
                        <span>{l("Khi nào đăng", "When to post", "发布时间")}</span>
                        <SchedulePicker
                          value={current.scheduled_at}
                          min={minimumScheduleValue()}
                          onChange={(next) => updateItem(current.file_path, { scheduled_at: next })}
                        />
                      </div>
                    </div>
                  </section>

                  <div className="pc-actions">
                    <button className="primary-button pc-submit" disabled={!canSubmit} onClick={() => void publish()}>
                      <Send size={14} />
                      {publishLabel}
                      <kbd>Ctrl+↵</kbd>
                    </button>
                    <span className="pc-count">
                      {items.length} video{publishHint ? ` · ${publishHint}` : ""}
                    </span>
                  </div>
                </div>

                <aside className="pc-phone-col">
                  <div className="pc-phone">
                    <div className="pc-phone-screen" style={{ "--ratio": previewRatio } as CSSProperties}>
                      <InlineVideo key={current.file_path} path={current.file_path} onRatio={setPreviewRatio} />
                    </div>
                  </div>
                  <small className="pc-phone-note">
                    {current.scheduled_at
                      ? `${l("Hẹn giờ", "Scheduled", "定时")}: ${formatDateTime(current.scheduled_at)}`
                      : l("Đăng ngay khi bấm Đăng", "Posts as soon as you press Publish", "点击发布后立即发布")}
                  </small>
                </aside>
              </div>
            </>
          )}

        </div>

        {dragging && items.length > 0 && (
          <div className="pc-drop-overlay" aria-hidden="true">
            <Upload size={30} />
            {l("Thả video để thêm vào danh sách", "Drop to add the videos", "松开以添加视频")}
          </div>
        )}
      </section>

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
      {ingest === "phone" && (
        <MobileUploadDialog onClose={() => setIngest(null)} onImport={async (record) => addFilePaths([record.path])} />
      )}
      {ingest === "link" && (
        <VideoLinkDialog onClose={() => setIngest(null)} onImport={async (record) => addFilePaths([record.path])} />
      )}
    </div>
  );
}
