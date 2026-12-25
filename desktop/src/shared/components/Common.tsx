import type { ReactNode } from "react";
import { AlertTriangle, Ban, Check, CircleAlert, Clock3, ExternalLink, Inbox, LoaderCircle, Minus, Trash2, X } from "lucide-react";
import { useEffect, useRef } from "react";
import { useI18n } from "../i18n";
import { PLATFORM_NAME, PlatformLogo } from "./PlatformLogo";
import type { PlatformKey } from "../types";

export function Section({
  title,
  action,
  children,
  className = "",
}: {
  title: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`section ${className}`}>
      <header className="section-header">
        <h2>{title}</h2>
        {action}
      </header>
      {children}
    </section>
  );
}

export function StatusPill({
  text,
  tone = "neutral",
}: {
  text: string;
  tone?: "success" | "danger" | "warning" | "info" | "neutral";
}) {
  return (
    <span className={`status-pill ${tone}`}>
      <i />
      {text}
    </span>
  );
}

export type PlatformResult = {
  status?: string;
  last_error?: string;
  post_url?: string;
  removal?: string;
  removal_error?: string;
};

/** Platforms whose published posts Relay can delete. */
const REMOVABLE: readonly string[] = ["tiktok", "youtube", "facebook", "x", "instagram", "threads"];

/** A small icon after the platform name. A failure gets "!" and not "✕", which reads as a remove button. */
function ResultIcon({ status }: { status: string }) {
  if (status === "success") return <Check size={11} strokeWidth={3} aria-hidden="true" />;
  if (status === "failed") return <CircleAlert size={11} strokeWidth={2.5} aria-hidden="true" />;
  if (status === "waiting_cooldown") return <Clock3 size={11} aria-hidden="true" />;
  if (status === "skipped") return <Minus size={11} aria-hidden="true" />;
  return null;
}

export function PlatformMarks({
  platforms,
  failedPlatforms = [],
  results,
  onlyEnabled = false,
  onRemove,
}: {
  platforms: Partial<Record<PlatformKey, boolean>> | PlatformKey[];
  failedPlatforms?: PlatformKey[];
  /** When given, each mark shows that platform's own result (done, failed, skipped, waiting). */
  results?: Partial<Record<string, PlatformResult>>;
  /** Hide the platforms this video is not published to. */
  onlyEnabled?: boolean;
  /** When given, a published Facebook, Instagram or Threads post gets a delete button. */
  onRemove?: (platform: PlatformKey) => void;
}) {
  const { l } = useI18n();
  const enabled = Array.isArray(platforms)
    ? new Set(platforms)
    : new Set(
        Object.entries(platforms)
          .filter(([, value]) => value)
          .map(([key]) => key),
      );
  const failed = new Set(failedPlatforms);
  const resultText = (status: string) =>
    ({
      success: l("Đã đăng, chưa lưu link", "Published, no post link recorded", "已发布，尚未保存链接"),
      failed: l("Đăng thất bại", "Publishing failed", "发布失败"),
      skipped: l("Đã bỏ qua", "Skipped", "已跳过"),
      uploading: l("Đang đăng", "Publishing", "正在发布"),
      waiting_cooldown: l("Chờ giãn cách", "Waiting for the gap between posts", "等待发布间隔"),
      waiting_verification: l("Chờ xác minh", "Awaiting verification", "等待验证"),
    })[status] || l("Chưa đăng", "Not published yet", "尚未发布");
  const resultMark = (platform: PlatformKey, title: string) => {
    if (!enabled.has(platform)) {
      return (
        <span title={title} data-platform={platform}>
          <PlatformLogo platform={platform} />
          {PLATFORM_NAME[platform]}
        </span>
      );
    }
    const result = results?.[platform];
    const status = String(result?.status || "pending");
    const detail = String(result?.last_error || "").trim();
    const postUrl = status === "success" ? String(result?.post_url || "").trim() : "";
    const removal = status === "success" ? String(result?.removal || "") : "";
    if (removal === "removed" || removal === "removing") {
      // An icon and not words: the queue columns are only as wide as the platform name.
      const text = removal === "removed"
        ? l("Đã xoá bài", "Post deleted", "帖子已删除")
        : l("Đang xoá bài…", "Deleting the post…", "正在删除帖子…");
      return (
        <span className={`result result-${removal}`} data-platform={platform} title={`${title} · ${text}`}>
          <PlatformLogo platform={platform} />
          {PLATFORM_NAME[platform]}
          {removal === "removed"
            ? <Ban size={11} role="img" aria-label={text} />
            : <LoaderCircle size={11} className="spin" role="img" aria-label={text} />}
        </span>
      );
    }
    if (postUrl) {
      const link = (
        <a
          className="result result-success result-link"
          data-platform={platform}
          href={postUrl}
          title={`${title} · ${l("Bấm để mở bài đăng", "Click to open the post", "点击打开帖子")}
${postUrl}`}
          onClick={(event) => {
            event.preventDefault();
            event.stopPropagation();
            void window.dyna?.openExternal(postUrl);
          }}
        >
          <PlatformLogo platform={platform} />
          {PLATFORM_NAME[platform]}
          {/* Green with the arrow already says it is up and opens. */}
          <ExternalLink size={11} aria-hidden="true" />
        </a>
      );
      if (!onRemove || !REMOVABLE.includes(platform)) return link;
      const failure = removal === "failed" ? String(result?.removal_error || "") : "";
      return (
        <div className="result-group" data-platform={platform}>
          {link}
          <button
            type="button"
            className={`result-remove${failure ? " failed" : ""}`}
            aria-label={l(`Xoá bài trên ${PLATFORM_NAME[platform]}`, `Delete the ${PLATFORM_NAME[platform]} post`, `删除 ${PLATFORM_NAME[platform]} 帖子`)}
            title={failure ? `${l("Chưa xoá được", "Not deleted", "未删除")}: ${failure}` : l("Xoá bài này trên nền tảng", "Delete this post", "删除此帖子")}
            onClick={(event) => {
              event.stopPropagation();
              onRemove(platform);
            }}
          >
            {failure ? <CircleAlert size={11} aria-hidden="true" /> : <Trash2 size={11} aria-hidden="true" />}
          </button>
        </div>
      );
    }
    return (
      <span
        className={`result result-${status}`}
        data-platform={platform}
        title={`${title} · ${resultText(status)}${detail ? ` — ${detail}` : ""}`}
      >
        <PlatformLogo platform={platform} />
        {PLATFORM_NAME[platform]}
        <ResultIcon status={status} />
      </span>
    );
  };
  const mark = (platform: PlatformKey, title: string) =>
    onlyEnabled && !enabled.has(platform) ? null : results ? (
      resultMark(platform, title)
    ) : (
      <span
        className={`${enabled.has(platform) ? `active ${platform}` : ""}${failed.has(platform) ? " failed" : ""}`}
        data-platform={platform}
        title={
          failed.has(platform)
            ? l(`${title} · Đăng thất bại`, `${title} · Publishing failed`, `${title} · 发布失败`)
            : title
        }
      >
        <PlatformLogo platform={platform} />
        {PLATFORM_NAME[platform]}
      </span>
    );
  return (
    <div className="platform-marks" aria-label={l("Nền tảng đăng", "Publishing platforms", "发布平台")}>
      {mark("tiktok", "TikTok")}
      {mark("youtube", "YouTube")}
      {mark("facebook", "Facebook Reels")}
      {mark("x", "X")}
      {mark("instagram", "Instagram Reels")}
      {mark("threads", "Threads")}
    </div>
  );
}

export function EmptyState({ message, error = false }: { message: string; error?: boolean }) {
  const Icon = error ? AlertTriangle : Inbox;
  return (
    <div className={`empty-state ${error ? "error" : ""}`}>
      <Icon size={19} />
      {message}
    </div>
  );
}

export function SkeletonRows({ count = 4 }: { count?: number }) {
  return (
    <div className="skeleton-list">
      {Array.from({ length: count }, (_, index) => (
        <div key={index} />
      ))}
    </div>
  );
}

type ModalEntry = { backdrop: { current: HTMLDivElement | null } };
const openModals: ModalEntry[] = [];

export function Modal({
  title,
  onClose,
  children,
  footer,
  className = "",
}: {
  title: string;
  onClose(): void;
  children: ReactNode;
  footer?: ReactNode;
  className?: string;
}) {
  const { l } = useI18n();
  const closeRef = useRef(onClose);
  const backdropRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    closeRef.current = onClose;
  }, [onClose]);
  // Escape closes only the dialog on top: a dialog opened from another one must not close both. A dialog that holds
  // another one is never on top; among the rest, the one opened last is.
  useEffect(() => {
    const me = { backdrop: backdropRef };
    openModals.push(me);
    const holdsAnother = (entry: ModalEntry) => Boolean(entry.backdrop.current?.querySelector(".modal-backdrop"));
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      const leaves = openModals.filter((entry) => !holdsAnother(entry));
      if (leaves[leaves.length - 1] === me) closeRef.current();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      openModals.splice(openModals.indexOf(me), 1);
    };
  }, []);

  return (
    <div
      ref={backdropRef}
      className="modal-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className={`modal-dialog ${className}`} role="dialog" aria-modal="true" aria-label={title}>
        <header>
          <h2>{title}</h2>
          <button className="icon-button" onClick={onClose} title={l("Đóng", "Close", "关闭")}>
            <X size={17} />
          </button>
        </header>
        <div className="modal-body">{children}</div>
        {footer && <footer>{footer}</footer>}
      </div>
    </div>
  );
}
