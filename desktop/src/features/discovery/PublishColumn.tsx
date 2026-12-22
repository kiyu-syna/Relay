import { LoaderCircle, Send, WandSparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { request } from "../../shared/api/client";
import { useI18n } from "../../shared/i18n";
import type { PlatformKey, PublishBatchResult } from "../../shared/types";
import { usePublishTargets } from "../publishing/hooks/usePublishTargets";
import { SchedulePicker } from "../publishing/SchedulePicker";
import { TargetPicker } from "../publishing/TargetPicker";
import { useYoutubeFits, youtubeFit, type VideoShape } from "../publishing/youtubeFit";
import { defaultBatchName, minimumScheduleValue } from "../publishing/utils";
import "../publishing/publishing.css";
import CaptionBox from "./CaptionBox";
import { fillOriginal, loadChosen, loadTemplates, startingCaption } from "./captionTemplates";
import PublishStatus, { type JobRef, type Sent } from "./PublishStatus";

type Draft = { caption: string; scheduledAt: string; done: string; sent?: Sent };

// Kept while the app is open: closing the window loses nothing, and the next video starts with the same targets.
const drafts = new Map<string, Draft>();
let lastTargets: Record<string, PlatformKey[]> = {};
let lastInstruction = "";

/** Writes the description of one video and publishes it from the window it is watched in. */
export default function PublishColumn({ path, videoId = "", shape, description, onOpenQueue }: {
  /** The file to publish, "" for a listed video that is not on this computer: videoId is downloaded then. */
  path: string;
  videoId?: string;
  /** The listed video's size and length, for when there is no file to read them from. */
  shape?: VideoShape;
  /** The video's description, in Vietnamese when it was translated: what {goc} stands for and the AI writes from. */
  description: string;
  onOpenQueue?(): void;
}) {
  const { l } = useI18n();
  const key = path || `douyin:${videoId}`;
  const fileFits = useYoutubeFits(path ? [path] : []);
  const youtubeFits = path ? fileFits : shape ? [youtubeFit(shape)] : undefined;
  const { profiles, targets, selectedTargets, toggleProfile, togglePlatform, youtubeTypes, setYoutubeType } = usePublishTargets(lastTargets);
  const [draft, setDraft] = useState<Draft>(() => {
    const kept = drafts.get(key) || { caption: startingCaption(), scheduledAt: "", done: "" };
    return { ...kept, caption: fillOriginal(kept.caption, description) };
  });
  const [instruction, setInstruction] = useState(lastInstruction);
  const [writing, setWriting] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const change = (changes: Partial<Draft>) =>
    setDraft((current) => {
      const next = { ...current, done: "", ...changes };
      drafts.set(key, next);
      return next;
    });

  useEffect(() => {
    lastTargets = targets;
  }, [targets]);

  // Fixed while the time is being chosen, so a minute passing does not turn a fresh choice red.
  const [scheduleMin, setScheduleMin] = useState(minimumScheduleValue);
  const tooSoon = Boolean(draft.scheduledAt) && !(new Date(draft.scheduledAt).getTime() > Date.now() + 30_000);
  const caption = fillOriginal(draft.caption, description);
  const missing = !caption
    ? l("Chưa có mô tả.", "No description yet.", "尚无文案。")
    : !selectedTargets.length
      ? l("Chưa chọn hồ sơ đăng.", "No Profile selected.", "未选择配置文件。")
      : tooSoon
        ? l("Giờ hẹn đã qua hoặc quá gần.", "The time is past or too soon.", "定时已过或过近。")
        : "";

  async function writeCaption() {
    setError("");
    setWriting(true);
    try {
      const result = await request<{ caption: string }>("/api/assistant/captions/generate", {
        method: "POST",
        body: {
          original_description: description || draft.caption,
          instruction: instruction.trim(),
          video_label: path.split(/[\\/]/).pop() || videoId,
        },
        timeoutMs: 90_000,
      });
      // The template's hashtags stay under what the AI writes.
      const kept = loadTemplates()
        .filter((item) => item.id === loadChosen())
        .map((item) => fillOriginal(item.text, description))
        .find((text) => draft.caption.includes(text));
      if (result.caption.trim()) change({ caption: [result.caption.trim(), kept].filter(Boolean).join("\n") });
      else setError(l("AI chưa viết được mô tả.", "The AI wrote nothing.", "AI 未能生成文案。"));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setWriting(false);
    }
  }

  async function publish() {
    setError("");
    setSubmitting(true);
    try {
      const batch = { batch_name: defaultBatchName(), hold_unscheduled: false, targets: selectedTargets };
      const when = draft.scheduledAt ? new Date(draft.scheduledAt).toISOString() : "";
      if (!path) {
        const started = await request<{ session_id?: string }>("/api/discovery/publish", {
          method: "POST",
          body: { ...batch, items: [{ video_id: videoId, caption, scheduled_at: when }] },
        });
        change({
          sent: { sessionId: started.session_id },
          done: when
            ? l("Đang tải video, tải xong sẽ đặt lịch đăng.", "Downloading, then it is scheduled.", "正在下载，完成后排期。")
            : l("Đang tải video, tải xong sẽ vào hàng đợi đăng.", "Downloading, then it is queued.", "正在下载，完成后加入队列。"),
        });
        return;
      }
      const result = await request<PublishBatchResult & { jobs?: JobRef[] }>("/api/publisher/jobs", {
        method: "POST",
        body: { ...batch, items: [{ file_path: path, caption, scheduled_at: when }] },
        timeoutMs: 120_000,
      });
      change({
        sent: { jobs: result.jobs },
        done: when
          ? l(`Đã đặt lịch đăng.`, `Scheduled (${result.job_count} jobs).`, `已排期（${result.job_count} 个任务）。`)
          : l(`Đã đưa vào hàng đợi đăng.`, `Queued for publishing (${result.job_count} jobs).`, `已加入发布队列（${result.job_count} 个任务）。`),
      });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <aside className="disc-publish">
      <h3>{l("Đăng bài", "Publish", "发布")}</h3>
      <CaptionBox value={draft.caption} original={description} onChange={(caption) => change({ caption })} />
      <div className="disc-publish-ai">
        <input
          value={instruction}
          maxLength={4000}
          aria-label={l("Yêu cầu cho AI", "Instructions for AI", "给 AI 的提示词")}
          placeholder={l("Yêu cầu cho AI: gây tò mò...", "AI instructions: curious tone...", "提示词：引人好奇…")}
          onChange={(event) => {
            lastInstruction = event.target.value;
            setInstruction(event.target.value);
          }}
        />
        <button className="small-button" disabled={writing || !instruction.trim()} onClick={() => void writeCaption()}>
          {writing ? <LoaderCircle size={13} className="spin" /> : <WandSparkles size={13} />}
          {l("Mô tả AI", "AI caption", "AI 文案")}
        </button>
      </div>

      <section className="pc-sec">
        <h4>{l("Đăng lên", "Publish to", "发布到")}</h4>
        <div className="pc-card2">
          <div className="pc-field">
            <TargetPicker profiles={profiles} targets={targets} toggleProfile={toggleProfile} togglePlatform={togglePlatform} youtubeTypes={youtubeTypes} setYoutubeType={setYoutubeType} youtubeFits={youtubeFits} />
          </div>
          <div className="pc-field">
            <span>{l("Khi nào đăng", "When to post", "发布时间")}</span>
            <SchedulePicker value={draft.scheduledAt} min={scheduleMin} onChange={(next) => {
              if (next && !draft.scheduledAt) {
                const fresh = minimumScheduleValue();
                setScheduleMin(fresh);
                change({ scheduledAt: fresh });
              } else change({ scheduledAt: next });
            }} />
          </div>
        </div>
      </section>

      <div className="disc-publish-end">
        <PublishStatus
          sent={draft.sent}
          videoId={path ? "" : videoId}
          message={draft.done}
          error={error}
          onRetry={() => change({ sent: undefined })}
        />
        {draft.done && onOpenQueue && (
          <button className="small-button" onClick={onOpenQueue}>
            {l("Xem hàng đợi", "See the queue", "查看队列")}
          </button>
        )}
        {!draft.done && missing && <small>{missing}</small>}
        <button className="primary-button pc-submit" disabled={Boolean(missing) || Boolean(draft.done) || submitting || writing} onClick={() => void publish()}>
          <Send size={14} />
          {submitting
            ? l("Đang gửi...", "Creating jobs...", "正在创建任务...")
            : draft.scheduledAt
              ? l("Đặt lịch đăng", "Schedule", "定时发布")
              : l("Đăng ngay", "Publish now", "立即发布")}
        </button>
      </div>
    </aside>
  );
}
