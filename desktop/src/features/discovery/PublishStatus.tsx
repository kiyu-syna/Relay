import { AlertCircle, CheckCircle2, ExternalLink, LoaderCircle, RotateCcw, Square } from "lucide-react";
import { useState, type ReactNode } from "react";
import { request } from "../../shared/api/client";
import { StatusPill, type PlatformResult } from "../../shared/components/Common";
import { isRetryWaiting, jobLabel, jobTone, orderQueueRows, partialFailure, PLATFORM_KEYS, scheduledPillText, TERMINAL_STATUSES, useNow } from "../../shared/components/JobCells";
import { PLATFORM_NAME, PlatformLogo } from "../../shared/components/PlatformLogo";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import type { DouyinSelectionSession, Job, PlatformKey } from "../../shared/types";
import { usePublishQueue } from "../publishing/hooks/usePublishQueue";

export type JobRef = { profile_id: string; video_id: string };

/** What one press of Publish created: a download that turns into jobs, or the jobs themselves. */
export type Sent = { sessionId?: string; jobs?: JobRef[] };

type Session = DouyinSelectionSession & { publish_result?: { jobs?: JobRef[] }; last_error?: string };

type Props = {
  sent?: Sent;
  /** The listed video's id: jobs made from it earlier are shown too. "" for an edited file. */
  videoId: string;
  /** What was said when Publish was pressed, shown until something newer is known. */
  message: string;
  error: string;
  onRetry(): void;
};

function Line({ tone, busy, children }: { tone: "error" | "success"; busy?: boolean; children: string }) {
  const Icon = busy ? LoaderCircle : tone === "error" ? AlertCircle : CheckCircle2;
  return (
    <div className={`pc-result ${tone}`} role="status">
      <Icon size={13} className={busy ? "spin" : undefined} />
      <span>{children}</span>
    </div>
  );
}

/** One platform of one job: its name over how far it got. Opens the post once there is a link. */
function PlatformTile({ platform, result }: { platform: PlatformKey; result?: PlatformResult }) {
  const { l } = useI18n();
  const state = result?.status || "pending";
  const url = state === "success" ? result?.post_url || "" : "";
  const text = url
    ? l("Xem bài", "View post", "查看帖子")
    : {
        success: l("Đã đăng", "Published", "已发布"),
        failed: l("Lỗi", "Failed", "失败"),
        uploading: l("Đang đăng", "Publishing", "发布中"),
        skipped: l("Bỏ qua", "Skipped", "已跳过"),
      }[state] || l("Chờ", "Waiting", "等待");
  const content = (
    <>
      <span>
        <PlatformLogo platform={platform} />
        {PLATFORM_NAME[platform]}
      </span>
      <small>
        {state === "uploading" && <LoaderCircle size={11} className="spin" />}
        {state === "success" && !url && <CheckCircle2 size={11} />}
        {state === "failed" && <AlertCircle size={11} />}
        {text}
        {url && <ExternalLink size={11} />}
      </small>
      {result?.last_error && ["failed", "skipped", "unconfirmed"].includes(state) && <span className="disc-tile-error">{result.last_error}</span>}
    </>
  );
  if (!url) {
    return (
      <div className={`disc-tile ${state}`} title={result?.last_error || undefined}>
        {content}
      </div>
    );
  }
  return (
    <a
      className={`disc-tile ${state}`}
      href={url}
      title={url}
      onClick={(event) => {
        event.preventDefault();
        void window.dyna?.openExternal(url);
      }}
    >
      {content}
    </a>
  );
}

/** Follows the download of a listed video until its jobs exist. */
function Download({ sessionId, message, onJobs, onRetry }: { sessionId: string; message: string; onJobs(jobs: JobRef[]): ReactNode; onRetry(): void }) {
  const { l } = useI18n();
  const session = usePolling<{ session: Session }>(`/api/publisher/douyin-selections/${encodeURIComponent(sessionId)}`, 1_500).data?.session;

  if (!session) return message ? <Line tone="success" busy>{message}</Line> : null;
  if (session.status === "published") return <>{onJobs(session.publish_result?.jobs || [])}</>;
  if (session.status === "preparing") {
    const downloading = session.items.some((item) => item.status !== "downloaded");
    return (
      <Line tone="success" busy>
        {downloading ? l("Đang tải video...", "Downloading...", "正在下载...") : l("Đã tải xong, đang đưa vào hàng đợi đăng...", "Downloaded, creating jobs...", "下载完成，正在创建任务...")}
      </Line>
    );
  }
  const reason = session.items.find((item) => item.last_error)?.last_error || session.last_error;
  const retry = async () => {
    // The failed attempt would otherwise stay as a draft on the Publish page.
    await request(`/api/publisher/douyin-selections/${encodeURIComponent(sessionId)}`, { method: "DELETE" }).catch(() => undefined);
    onRetry();
  };
  return (
    <>
      <Line tone="error">{reason || l("Đã hủy lượt đăng này.", "This publish was cancelled.", "本次发布已取消。")}</Line>
      <button className="small-button" onClick={() => void retry()}>
        {l("Thử lại", "Try again", "重试")}
      </button>
    </>
  );
}

/** Where this video stands on each Profile and platform, kept current while the window is open. */
export default function PublishStatus({ sent, videoId, message, error, onRetry }: Props) {
  const { l } = useI18n();
  const now = useNow();
  const [actionError, setActionError] = useState("");
  const { jobs: queue, busyJob, jobAction } = usePublishQueue({ l, setMessage: () => undefined, setError: setActionError });
  const all = queue.data?.jobs || [];

  const rows = (created: JobRef[]) => {
    const wanted = new Set(created.map((job) => `${job.profile_id}:${job.video_id}`));
    return all.filter((job) => wanted.has(`${job.profile_id}:${job.video_id}`) || (videoId && job.video_id === videoId));
  };

  const list = (jobs: Job[]) =>
    jobs.length > 0 && (
      <ul className="disc-status" aria-label={l("Trạng thái đăng", "Publish status", "发布状态")}>
        {orderQueueRows(jobs).map((job) => {
          const partial = partialFailure(job);
          const failed = job.status.startsWith("failed") || job.status === "cancelled";
          const action = failed ? "retry" : "cancel";
          return (
            <li key={`${job.profile_id}:${job.video_id}`}>
              <div className="disc-status-head" title={job.last_error || undefined}>
                {/* Only needed to tell one Profile's card from another's. */}
                {jobs.length > 1 && <b className="mono">P{job.profile_id}</b>}
                <StatusPill
                  text={job.status === "scheduled" && job.scheduled_at ? scheduledPillText(job, now, l) : jobLabel(job.status, l, 0, partial, isRetryWaiting(job))}
                  tone={jobTone(job.status, Boolean(partial))}
                />
                {(failed || !TERMINAL_STATUSES.has(job.status)) && (
                  <button
                    className={`small-button${failed ? "" : " danger"}`}
                    disabled={busyJob === `${job.profile_id}:${job.video_id}:${action}`}
                    onClick={() => void jobAction(action, job)}
                  >
                    {failed ? <RotateCcw size={12} /> : <Square size={11} />}
                    {failed ? l("Thử lại", "Retry", "重试") : l("Dừng", "Stop", "停止")}
                  </button>
                )}
              </div>
              <div className="disc-status-platforms">
                {PLATFORM_KEYS.filter((key) => job.enabled_platforms?.includes(key)).map((key) => (
                  <PlatformTile key={key} platform={key} result={job.platforms?.[key]} />
                ))}
              </div>
            </li>
          );
        })}
      </ul>
    );

  const withActionError = (content: ReactNode) => (
    <>
      {content}
      {actionError && <Line tone="error">{actionError}</Line>}
    </>
  );

  if (error) return withActionError(<><Line tone="error">{error}</Line>{list(rows(sent?.jobs || []))}</>);

  if (sent?.sessionId) {
    return withActionError(
      <Download
        sessionId={sent.sessionId}
        message={message}
        onRetry={onRetry}
        onJobs={(created) => list(rows(created)) || <Line tone="success">{l("Đã đưa vào hàng đợi đăng.", "Queued for publishing.", "已加入发布队列。")}</Line>}
      />
    );
  }
  const shown = rows(sent?.jobs || []);
  // The jobs say more than the message written when Publish was pressed.
  return withActionError(list(shown) || (message && <Line tone="success">{message}</Line>));
}
