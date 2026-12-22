import { X } from "lucide-react";
import { useEffect, type MouseEvent } from "react";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import "./live-publish.css";

export interface LiveShot {
  name: string;
  platform: string;
  profile_id: string;
  step: number;
  total_steps?: number;
  message: string;
  level: string;
  /** "unconfirmed": sent, but the platform never said it is up. */
  status: "running" | "done" | "unconfirmed" | "failed";
  seconds_old: number;
  image: string;
  image_seconds_old?: number;
  error?: string;
  post_url?: string;
}

export const PLATFORM_NAMES: Record<string, string> = { facebook: "Facebook", tiktok: "TikTok", youtube: "YouTube", x: "X", instagram: "Instagram", threads: "Threads" };
const LARGE_POLL_MS = 1_000;

type Localize = ReturnType<typeof useI18n>["l"];

export function stateLabel(shot: LiveShot, l: Localize) {
  if (shot.status === "done") return l("Xong", "Done", "完成");
  if (shot.status === "unconfirmed") return l("Chưa xác nhận", "Not confirmed", "未确认");
  if (shot.status === "failed") return l("Không thành công", "Failed", "失败");
  const steps = `${shot.step}/${shot.total_steps ?? 7}`;
  return shot.step
    ? l(`Bước ${steps}`, `Step ${steps}`, `步骤 ${steps}`)
    : l("Đang chuẩn bị", "Preparing", "准备中");
}

function messageText(shot: LiveShot, l: Localize) {
  if (shot.status !== "failed" && shot.status !== "unconfirmed") return shot.message;
  return shot.error || shot.message || l("Không nhận được lý do lỗi.", "No failure reason was recorded.", "未记录失败原因。");
}

function openLink(event: MouseEvent, url: string) {
  if (!window.dyna?.openExternal) return;
  event.preventDefault();
  void window.dyna.openExternal(url);
}

/** What the upload is doing or why it stopped, with its links opening in the external browser. */
export function ShotMessage({ shot }: { shot: LiveShot }) {
  const { l } = useI18n();
  const text = messageText(shot, l);
  const ended = shot.status === "done" || shot.status === "unconfirmed";
  return (
    <>
      <p className="live-message" title={text}>
        {text.split(/(https?:\/\/[^\s<>"']+)/g).map((part, index) =>
          /^https?:\/\//.test(part) ? (
            <a key={index} href={part} title={part} target="_blank" rel="noreferrer" onClick={(event) => openLink(event, part)}>
              {part}
            </a>
          ) : (
            part
          ),
        )}
      </p>
      {ended && shot.post_url && !text.includes(shot.post_url) && (
        <a
          className="live-post-link"
          href={shot.post_url}
          target="_blank"
          rel="noreferrer"
          onClick={(event) => openLink(event, shot.post_url!)}
        >
          {shot.status === "done"
            ? l("Xem bài đăng", "View post", "查看帖子")
            : l("Mở link để kiểm tra", "Open the link to check", "打开链接检查")}
        </a>
      )}
    </>
  );
}

/** One upload, enlarged. Asking for it by name is what makes the backend take its picture about every second. */
export function LiveLarge({ listed, onClose }: { listed: LiveShot; onClose(): void }) {
  const { l } = useI18n();
  const path = `/api/publisher/live/${encodeURIComponent(listed.name)}`;
  const shot = usePolling<{ shot: LiveShot | null }>(path, LARGE_POLL_MS).data?.shot ?? listed;
  const name = PLATFORM_NAMES[shot.platform] ?? shot.platform;
  const age = shot.image_seconds_old ?? shot.seconds_old;

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="modal-backdrop live-large" onClick={onClose}>
      <section
        role="dialog"
        aria-modal="true"
        aria-label={l(`Theo dõi bài đăng ${name}`, `Watching the ${name} upload`, `查看 ${name} 发布进度`)}
        data-status={shot.status}
        data-level={shot.level}
        onClick={(event) => event.stopPropagation()}
      >
        <header>
          <p>
            <b>{name}</b> · {l("Hồ sơ", "Profile", "配置")} {shot.profile_id}
          </p>
          <span className="live-state">{stateLabel(shot, l)}</span>
          {shot.image && shot.status === "running" && (
            <small>
              {age < 3
                ? l("Ảnh vừa chụp", "Picture just taken", "刚刚截取")
                : l(`Ảnh chụp ${age} giây trước`, `Picture from ${age}s ago`, `${age} 秒前截取`)}
            </small>
          )}
          <button type="button" autoFocus onClick={onClose} aria-label={l("Đóng", "Close", "关闭")}>
            <X size={18} />
          </button>
        </header>
        {shot.image ? (
          <img src={shot.image} alt={name} />
        ) : (
          <div className="live-large-empty">{l("Chưa có ảnh", "No picture yet", "暂无截图")}</div>
        )}
        <div className="live-large-message">
          <ShotMessage shot={shot} />
        </div>
      </section>
    </div>
  );
}
