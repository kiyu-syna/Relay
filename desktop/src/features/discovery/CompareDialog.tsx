import { X } from "lucide-react";
import { useEffect } from "react";
import { useI18n } from "../../shared/i18n";
import PublishColumn from "./PublishColumn";
import { follow, LocalStage, type VideoFacts, VideoInfo } from "./VideoPreview";

/** A video from the edit list: what was downloaded and, once there is one, what came out, side by side. */
export default function CompareDialog({ title, info, original, edited, onOpenQueue, onClose }: {
  title: string;
  /** What is known about the original video; an old edit may have none left. */
  info?: VideoFacts;
  original: string;
  edited: string;
  onOpenQueue?(): void;
  onClose(): void;
}) {
  const { l } = useI18n();

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={onClose}>
      <section className={`disc-preview${original && edited ? " compare" : ""}${edited ? " publishing" : ""}`} role="dialog" aria-modal="true" aria-label={title} onMouseDown={(event) => event.stopPropagation()}>
        <div className="disc-pair" onPlayCapture={follow} onPauseCapture={follow} onSeekedCapture={follow}>
          {original && (
            <div className="disc-stage">
              <span className="disc-stage-tag">{l("Bản gốc", "Original", "原视频")}</span>
              {/* Silent beside the edit, so the two sounds do not run over each other. */}
              <LocalStage path={original} muted={Boolean(edited)} />
            </div>
          )}
          {edited && (
            <div className="disc-stage edited">
              <span className="disc-stage-tag">{l("Đã edit", "Edited", "编辑后")}</span>
              <LocalStage path={edited} />
            </div>
          )}
        </div>
        <aside className="disc-side">
          <header>
            <span />
            <button className="icon-button" onClick={onClose} title={l("Đóng (Esc)", "Close (Esc)", "关闭 (Esc)")}>
              <X size={16} />
            </button>
          </header>
          {info ? <VideoInfo video={info} /> : <p className="disc-side-about">{title}</p>}
        </aside>
        {edited && <PublishColumn key={edited} path={edited} description={info?.desc_vi || info?.desc || ""} onOpenQueue={onOpenQueue} />}
      </section>
    </div>
  );
}
