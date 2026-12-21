import { ChevronDown, FolderOpen, Languages, LoaderCircle, RotateCcw, Send, X } from "lucide-react";
import { useEffect, useState } from "react";
import { request } from "../../shared/api/client";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import { LocalVideoThumb } from "../publishing/LocalVideoThumb";
import CompareDialog from "./CompareDialog";
import type { VideoFacts } from "./VideoPreview";

export type EditVideo = {
  video_id: string;
  title: string;
  author: string;
  cover_url: string;
  state: "downloading" | "waiting" | "running" | "done" | "failed" | "cancelled";
  progress: number;
  message: string;
  output_path: string;
  /** The downloaded original. */
  input_path?: string;
  /** What the table knew about it when the edit was asked for. */
  info?: VideoFacts | null;
};

export type EditBatch = {
  id: string;
  status: "downloading" | "setup" | "running" | "paused" | "done" | "cancelled" | "interrupted";
  message: string;
  /** DynaCut's settings panel for this batch, while it waits for Start. */
  panel_url?: string;
  /** Embedded processing page; kept alive by the application shell across tab changes. */
  runner_url?: string;
  /** Start has been pressed at least once. */
  started?: boolean;
  videos: EditVideo[];
};

/** How far the whole batch is; while downloading it is the download that is counted. */
export function totalPercent(batch: EditBatch) {
  if (!batch.videos.length) return 0;
  const sum = batch.videos.reduce((total, video) => {
    const downloaded = batch.status === "downloading" && video.state !== "downloading";
    return total + (video.state === "done" || video.state === "failed" || downloaded ? 100 : video.progress);
  }, 0);
  return Math.round(sum / batch.videos.length);
}

function Bar({ value }: { value: number }) {
  return (
    <span className="disc-bar">
      <i style={{ width: `${value}%` }} />
    </span>
  );
}

/** Every video sent to automatic editing, from all runs: a button in the corner that opens a small list. */
export default function EditBatches({
  onPublish,
  onSettings,
  lookup,
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange(open: boolean): void;
  /** The listed or saved video of an id, for what an older edit did not keep. */
  lookup(videoId: string): VideoFacts | undefined;
  onPublish(paths: string[]): void;
  /** Shows the settings of a run that has videos left. */
  onSettings(batch: EditBatch): void;
}) {
  const { l } = useI18n();
  const polled = usePolling<{ batches: EditBatch[] }>("/api/edit-batches", 2000);
  const [error, setError] = useState("");
  const [watching, setWatching] = useState<EditVideo | null>(null);
  useEffect(() => {
    if (!open || watching) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onOpenChange(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, watching, onOpenChange]);
  // Settings that were never started are only in the panel, not in this list.
  const batches = (polled.data?.batches || []).filter((batch) => batch.status !== "setup" || batch.started);
  if (!batches.length) return null;

  const rows = batches.flatMap((batch) => batch.videos.map((video) => ({ batch, video })));
  const finished = rows.filter(({ video }) => video.state === "done").map(({ video }) => video.output_path);

  async function remove(path: string) {
    setError("");
    try {
      await request(path, { method: "DELETE" });
      await polled.refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    }
  }

  const isBusy = (batch: EditBatch) => batch.status === "downloading" || batch.status === "running" || batch.status === "paused";
  const active = batches.filter(isBusy);
  const activeVideos = active.reduce((sum, batch) => sum + batch.videos.length, 0);
  const percent = activeVideos ? Math.round(active.reduce((sum, batch) => sum + totalPercent(batch) * batch.videos.length, 0) / activeVideos) : 0;
  const title = l("Video đã dịch", "Translated videos", "已翻译的视频");

  /** The second line of a row: how far it is, or why it stopped. */
  function state(batch: EditBatch, video: EditVideo) {
    if (video.state === "done") return <span className="disc-edit-state done">{l("Đã xong", "Done", "完成")}</span>;
    if (video.state === "failed") return <span className="disc-edit-state failed" title={video.message}>{video.message || l("Lỗi", "Failed", "失败")}</span>;
    const stopped = batch.status === "cancelled" || batch.status === "interrupted" || batch.status === "setup";
    if (stopped || batch.status === "paused") {
      const text = batch.message || (batch.status === "paused" ? l("Tạm dừng", "Paused", "已暂停") : l("Chưa chạy xong", "Not finished", "未完成"));
      return <span className="disc-edit-state" title={text}>{text}</span>;
    }
    if (video.state === "waiting") return <span className="disc-edit-state">{l("Đang chờ", "Waiting", "等待中")}</span>;
    return (
      <span className="disc-edit-progress">
        <Bar value={video.progress} />
        <span>
          {video.state === "downloading" ? `${l("Tải", "Download", "下载")} ` : ""}
          {video.progress}%
        </span>
      </span>
    );
  }

  return (
    <>
      {!open && (
        <button className="disc-fab" onClick={() => onOpenChange(true)}>
          {active.length ? <LoaderCircle size={16} className="spin" /> : <Languages size={16} />}
          {active.length ? `${l("Đang dịch", "Translating", "翻译中")} ${percent}%` : title}
          <b>{rows.length}</b>
        </button>
      )}
      {open && (
        <aside className="disc-tray" aria-label={title}>
          <header>
            <h3>
              {title} <b>{rows.length}</b>
            </h3>
            {finished.length > 1 && (
              <button className="small-button" onClick={() => onPublish(finished)} title={l("Đưa hết vào trang Đăng bài", "Send all to the Publish page", "全部添加到发布页")}>
                <Send size={12} /> {l("Đăng hết", "Publish all", "全部发布")} ({finished.length})
              </button>
            )}
            <button className="icon-button" onClick={() => onOpenChange(false)} title={l("Thu nhỏ", "Minimise", "收起")}>
              <ChevronDown size={16} />
            </button>
          </header>
          <ul className="disc-edits">
            {rows.map(({ batch, video }) => (
              <li key={`${batch.id}-${video.video_id}`}>
                {video.state === "done" ? (
                  <LocalVideoThumb path={video.output_path} title={l("Xem bản gốc và bản đã dịch", "Watch the original and the result", "对比观看")} onOpen={() => setWatching(video)} />
                ) : (
                  video.cover_url ? <img className="disc-edit-cover" src={video.cover_url} alt="" referrerPolicy="no-referrer" /> : <span className="disc-edit-cover" />
                )}
                <div>
                  <button
                    type="button"
                    className="disc-edit-title"
                    title={video.title}
                    disabled={!video.input_path && video.state !== "done"}
                    onClick={() => setWatching(video)}
                  >
                    {video.info?.desc_vi || video.title}
                  </button>
                  {state(batch, video)}
                </div>
                <span className="disc-edit-actions">
                  {video.state === "done" && (
                    <>
                      <button className="icon-button" title={l("Viết mô tả và đăng", "Write and publish", "编写并发布")} aria-label={l("Đăng bài", "Publish", "发布")} onClick={() => setWatching(video)}>
                        <Send size={14} />
                      </button>
                      <button className="icon-button" title={l("Mở thư mục", "Show in folder", "打开所在文件夹")} onClick={() => void window.dyna?.revealFile(video.output_path)}>
                        <FolderOpen size={14} />
                      </button>
                    </>
                  )}
                  {!isBusy(batch) && video.state !== "done" && (
                    <button className="icon-button" title={l("Chạy lại", "Run again", "重新运行")} aria-label={l("Chạy lại", "Run again", "重新运行")} onClick={() => onSettings(batch)}>
                      <RotateCcw size={14} />
                    </button>
                  )}
                  <button
                    className="icon-button"
                    title={isBusy(batch) ? l("Hủy lượt dịch này", "Cancel this run", "取消") : l("Bỏ khỏi danh sách (file vẫn còn)", "Take off the list (the file stays)", "从列表移除")}
                    aria-label={isBusy(batch) ? l("Hủy", "Cancel", "取消") : l("Bỏ khỏi danh sách", "Remove from the list", "移除")}
                    onClick={() => void remove(isBusy(batch) ? `/api/edit-batches/${batch.id}` : `/api/edit-batches/${batch.id}/videos/${video.video_id}`)}
                  >
                    <X size={14} />
                  </button>
                </span>
              </li>
            ))}
          </ul>
          {error && <div className="action-error">{error}</div>}
        </aside>
      )}
      {watching && (
        <CompareDialog
          title={watching.title}
          info={lookup(watching.video_id) || watching.info || undefined}
          original={watching.input_path || ""}
          edited={watching.state === "done" ? watching.output_path : ""}
          onOpenQueue={() => {
            setWatching(null);
            onPublish([]);
          }}
          onClose={() => setWatching(null)}
        />
      )}
    </>
  );
}
