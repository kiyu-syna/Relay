import { Link2, Smartphone, Upload } from "lucide-react";
import type { KeyboardEvent } from "react";
import { useI18n } from "../../shared/i18n";

export interface UploadProgress {
  total: number;
  /** Videos already received. */
  done: number;
  /** How much of the current one has been sent, 0 to 1. */
  fraction: number;
  name: string;
}

interface PublishDropZoneProps {
  /** A file from the computer is being dragged over the list. */
  dragging: boolean;
  upload: UploadProgress | null;
  onPick(): void;
  onPhone(): void;
  onLink(): void;
}

/** What the publish list is before any video is in it: one big place to drop videos or click to choose them. */
export function PublishDropZone({ dragging, upload, onPick, onPhone, onLink }: PublishDropZoneProps) {
  const { l } = useI18n();
  const busy = Boolean(upload);

  function onKey(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    if (!busy) onPick();
  }

  return (
    <div className="pc-drop-wrap">
      <div
        className={`pc-drop${dragging ? " over" : ""}${busy ? " busy" : ""}`}
        role="button"
        tabIndex={0}
        aria-disabled={busy}
        onClick={() => !busy && onPick()}
        onKeyDown={onKey}
      >
        <Upload size={30} />
        {upload ? (
          <>
            <strong>
              {l("Đang nạp video", "Receiving videos", "正在接收视频")} {Math.min(upload.done + 1, upload.total)}/{upload.total}
            </strong>
            <span className="pc-drop-name">{upload.name}</span>
            <i className="pc-drop-bar">
              <em style={{ width: `${Math.round(upload.fraction * 100)}%` }} />
            </i>
          </>
        ) : (
          <>
            <strong>
              {dragging
                ? l("Thả video để thêm vào danh sách", "Drop to add the videos", "松开以添加视频")
                : l("Kéo thả video vào đây", "Drag videos here", "将视频拖到此处")}
            </strong>
            <span>{l("hoặc bấm để chọn file trên máy", "or click to choose files on this computer", "或点击选择本机文件")}</span>
            <small>mp4 · m4v · mov · webm · jpg · png</small>
            <kbd className="pc-drop-kbd">Ctrl + I</kbd>
          </>
        )}
      </div>
      <div className="pc-drop-sources">
        <button type="button" onClick={onPhone}>
          <Smartphone size={16} />
          <span><strong>{l("Từ điện thoại", "From your phone", "从手机")}</strong><small>{l("Quét mã QR để gửi video", "Scan a QR code to send videos", "扫码发送视频")}</small></span>
        </button>
        <button type="button" onClick={onLink}>
          <Link2 size={16} />
          <span><strong>{l("Từ link", "From a link", "从链接")}</strong><small>{l("Dán link video để tải về", "Paste video links to fetch", "粘贴视频链接下载")}</small></span>
        </button>
      </div>
    </div>
  );
}
