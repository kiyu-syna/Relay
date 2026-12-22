import { Bookmark, Check, ChevronDown, ChevronUp, ExternalLink, Heart, Send, Share2, Wand2, X } from "lucide-react";
import { type ReactNode, type SyntheticEvent, useEffect, useRef, useState } from "react";
import { request } from "../../shared/api/client";
import { useI18n } from "../../shared/i18n";
import { localVideoUrl } from "../publishing/LocalVideoThumb";
import PublishColumn from "./PublishColumn";
import { compactNumber, type DiscoveryVideo, sinceText } from "./discoveryModel";

/** A link that has shown nothing after this long is given up on. */
const LOAD_TIMEOUT_MS = 10_000;

/** Kept while the app is open, so the next video is as loud as the last one. */
const sound = { volume: 1, muted: false };

export const embedLink = (id: string) => `https://open.douyin.com/player/video?vid=${id}&autoplay=0`;

/** Douyin draws its player at this size whatever room it is given. */
const EMBED_HEIGHT = 720;

function DouyinPlayer({ videoId }: { videoId: string }) {
  const { l } = useI18n();
  const room = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(1);

  // In a short window the whole player is shrunk, or its play bar would be cut off.
  useEffect(() => {
    const element = room.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.height > 0) setScale(Math.min(1, entry.contentRect.height / EMBED_HEIGHT));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return (
    <div ref={room} className="disc-embed">
      <iframe
        src={embedLink(videoId)}
        title={l("Trình phát Douyin", "Douyin player", "抖音播放器")}
        allow="autoplay; fullscreen; encrypted-media"
        allowFullScreen
        referrerPolicy="no-referrer"
        // No pop-ups, and it can never take the app's own window elsewhere.
        sandbox="allow-scripts allow-same-origin allow-presentation"
        style={{ transform: `translate(-50%, -50%) scale(${scale})` }}
      />
    </div>
  );
}

/**
 * Plays the links the scan read, one after another. They expire after a few hours,
 * so when none works Douyin's own embedded player takes over: it needs only the video's id.
 */
function Player({ videoId, cover, quiet, localPath }: { videoId: string; cover: string; quiet: boolean; localPath: string }) {
  const { l } = useI18n();
  const [urls, setUrls] = useState<string[] | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [ready, setReady] = useState(false);
  const player = useRef<HTMLVideoElement>(null);
  const url = urls?.[attempt] ?? "";

  useEffect(() => {
    let alive = true;
    // The copy kept on this computer plays even after Douyin's links have expired.
    const links = localPath
      ? localVideoUrl(localPath).then((link) => ({ urls: [link] }))
      : request<{ urls: string[] }>(`/api/discovery/videos/${videoId}/play-urls`);
    links.then((result) => alive && setUrls(result.urls || [])).catch(() => alive && setUrls([]));
    return () => {
      alive = false;
    };
  }, [videoId]);

  useEffect(() => {
    const element = player.current;
    if (!element || !url) return;
    element.src = url;
    // Letting go of the link stops the download, not only the sound.
    return () => {
      element.removeAttribute("src");
      element.load();
    };
  }, [url]);

  function tryNext() {
    setReady(false);
    setAttempt(attempt + 1);
  }

  useEffect(() => {
    if (!url || ready) return;
    const timer = window.setTimeout(() => setAttempt(attempt + 1), LOAD_TIMEOUT_MS);
    return () => window.clearTimeout(timer);
  }, [url, ready, attempt]);

  // Beside the edited video the original is silent, so the two sounds do not run over each other.
  useEffect(() => {
    if (player.current && ready) player.current.muted = quiet || sound.muted;
  }, [quiet, ready]);

  if (urls && !url) {
    return (
      <>
        <DouyinPlayer videoId={videoId} />
        <p className="disc-stage-note">
          {l(
            "Link phát trực tiếp không dùng được nên đang dùng trình phát của Douyin: bấm Play để xem. Sau khi bấm, đưa chuột ra ngoài video để dùng lại phím tắt.",
            "The direct link did not work, so this is Douyin's player: press Play. Afterwards, move the mouse off the video to use the keys again.",
            "直链无法播放，已改用抖音播放器：点击播放。之后将鼠标移出视频即可继续使用快捷键。",
          )}
        </p>
      </>
    );
  }

  return (
    <video
      ref={player}
      controls
      autoPlay
      loop
      playsInline
      poster={cover || undefined}
      onError={() => url && tryNext()}
      onLoadedMetadata={(event) => {
        const element = event.currentTarget;
        // Sound without a picture means this copy cannot be decoded here.
        if (!element.videoWidth) return tryNext();
        element.volume = sound.volume;
        element.muted = quiet || sound.muted;
        setReady(true);
      }}
      onVolumeChange={(event) => {
        if (quiet) return;
        sound.volume = event.currentTarget.volume;
        sound.muted = event.currentTarget.muted;
      }}
    />
  );
}

/** A video file on this computer, played in a stage. */
export function LocalStage({ path, muted = false }: { path: string; muted?: boolean }) {
  const { l } = useI18n();
  const [src, setSrc] = useState("");
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let alive = true;
    localVideoUrl(path)
      .then((url) => alive && setSrc(url))
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, [path]);
  if (failed) return <p className="disc-stage-note">{l("Không mở được video này.", "This video cannot be opened.", "无法打开此视频。")}</p>;
  return src ? <video src={src} controls autoPlay loop playsInline muted={muted} onError={() => setFailed(true)} /> : null;
}

/** Play, pause and seek on one video are done on the other too, so the same moment is compared. */
export function follow(event: SyntheticEvent<HTMLDivElement>) {
  const from = event.target as HTMLVideoElement;
  const other = [...event.currentTarget.querySelectorAll("video")].find((video) => video !== from);
  if (!other) return;
  if (Math.abs(other.currentTime - from.currentTime) > 0.3) other.currentTime = from.currentTime;
  if (from.paused === other.paused) return;
  if (from.paused) other.pause();
  else void other.play()?.catch(() => undefined);
}

export type VideoFacts = Pick<DiscoveryVideo, "author" | "desc" | "desc_vi" | "likes" | "shares" | "collects" | "create_time" | "duration_s">;

/** Who posted the video, what its text says and how it did. */
export function VideoInfo({ video }: { video: VideoFacts }) {
  const { l } = useI18n();
  return (
    <>
      <div className="disc-side-about">
        <b>{video.author}</b>
        <section className="disc-text original">
          <span>{l("Bản gốc", "Original", "原文")}</span>
          <p lang="zh">{video.desc || "-"}</p>
        </section>
        {video.desc_vi && video.desc_vi !== video.desc && (
          <section className="disc-text translated">
            <span>{l("Tiếng Việt", "Vietnamese", "越南语")}</span>
            <p>{video.desc_vi}</p>
          </section>
        )}
      </div>

      {/* A video sent from the browser extension has no numbers. */}
      <dl hidden={!video.create_time}>
        <div className="like">
          <dt>
            <Heart size={12} /> Like
          </dt>
          <dd>{compactNumber(video.likes)}</dd>
        </div>
        <div className="share">
          <dt>
            <Share2 size={12} /> Share
          </dt>
          <dd>{compactNumber(video.shares)}</dd>
        </div>
        <div className="save">
          <dt>
            <Bookmark size={12} /> {l("Lưu", "Saves", "收藏")}
          </dt>
          <dd>{compactNumber(video.collects)}</dd>
        </div>
        <div className="wide">
          <dt>{l("Đăng", "Posted", "发布于")}</dt>
          <dd>{sinceText(video.create_time, l)}</dd>
        </div>
        <div>
          <dt>{l("Dài", "Length", "时长")}</dt>
          <dd>{Math.round(video.duration_s)}s</dd>
        </div>
      </dl>
    </>
  );
}

interface VideoPreviewProps {
  /** The kept copy of this video, "" when it is not saved. */
  localPath?: string;
  /** The finished edit of this video, "" when there is none: shown beside the original. */
  editedPath: string;
  /** null: no video is being watched; only the settings are shown, or kept loaded out of sight. */
  video: DiscoveryVideo | null;
  /** Where this video is in the list as filtered and sorted, starting at 0. */
  index: number;
  total: number;
  picked: boolean;
  pickedCount: number;
  maxPicked: number;
  onStep(step: -1 | 1): void;
  onToggle(): void;
  /** How many videos the edit button takes: the ones selected and this one. */
  editCount: number;
  /** DynaCut's settings column, left of the video. Always the first child, so it is never loaded twice. */
  settings: ReactNode;
  editing: boolean;
  busy: boolean;
  /** Missing when DynaCut is not integrated. */
  onAutoEdit?(): void;
  onClose(): void;
  onOpenExternal(): void;
  onOpenQueue?(): void;
}

export default function VideoPreview(props: VideoPreviewProps) {
  const { video, index, total, picked, pickedCount, maxPicked, onStep, onToggle, onClose, onOpenExternal, editCount, busy, onAutoEdit, settings, editing, editedPath, localPath = "" } = props;
  // While the settings are open there is room for one video only.
  const compare = Boolean(video && editedPath && !editing);
  // The publish column of a video that is not edited, opened by its button.
  const [posting, setPosting] = useState(false);
  const publishing = Boolean(video && !editing && (compare || posting));
  useEffect(() => {
    if (!video) setPosting(false);
  }, [video]);
  const { l } = useI18n();
  const dialog = useRef<HTMLElement>(null);
  const full = !picked && pickedCount >= maxPicked;
  const focusDialog = () => dialog.current?.focus({ preventScroll: true });
  /** Douyin's player takes the keyboard when clicked; the pointer back on the app hands the keys back. */
  const takeKeysBack = () => {
    // Only the player's frame: the settings frame keeps the keyboard while something is typed in it.
    const active = document.activeElement;
    if (active?.tagName === "IFRAME" && active.closest(".disc-stage")) focusDialog();
  };

  const shown = Boolean(video) || editing;
  // Focus leaves the button that opened this, or Space would press it again.
  useEffect(() => {
    if (shown) focusDialog();
  }, [shown]);

  useEffect(() => {
    if (!shown) return;
    // Caught before the player sees them, so up and down change video instead of the volume.
    function onKeyDown(event: KeyboardEvent) {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      // The keys belong to the description while it is being written.
      if (event.key !== "Escape" && (event.target as Element).closest?.(".disc-publish")) return;
      if (event.key === "Escape") onClose();
      else if (!video) return;
      else if (event.key === "ArrowUp") onStep(-1);
      else if (event.key === "ArrowDown") onStep(1);
      else if (event.key === " ") {
        if (!event.repeat) onToggle();
      } else return;
      event.preventDefault();
      event.stopPropagation();
    }
    // A focused button is pressed when Space is let go.
    function onKeyUp(event: KeyboardEvent) {
      if (event.key === " " && !(event.target as Element).closest?.(".disc-publish")) event.preventDefault();
    }
    window.addEventListener("keydown", onKeyDown, true);
    window.addEventListener("keyup", onKeyUp, true);
    return () => {
      window.removeEventListener("keydown", onKeyDown, true);
      window.removeEventListener("keyup", onKeyUp, true);
    };
  });

  return (
    <div className={shown ? "modal-backdrop" : "disc-offstage"} role="presentation" onMouseDown={video ? onClose : undefined} onMouseOver={takeKeysBack}>
      <section
        ref={dialog}
        tabIndex={-1}
        className={`disc-preview${!video ? " settings-only" : editing ? " editing" : compare ? " compare publishing" : publishing ? " publishing" : ""}`}
        role={shown ? "dialog" : undefined}
        aria-modal={shown || undefined}
        aria-label={l("Xem video", "Watch video", "观看视频")}
        onMouseDown={(event) => event.stopPropagation()}
      >
        {settings}

        {video && (
        <>
        <div className="disc-pair" onPlayCapture={follow} onPauseCapture={follow} onSeekedCapture={follow}>
          <div className="disc-stage">
            {compare && <span className="disc-stage-tag">{l("Bản gốc", "Original", "原视频")}</span>}
            <Player key={video.aweme_id} videoId={video.aweme_id} cover={video.cover_url} quiet={compare} localPath={localPath} />
          </div>
          {compare && (
            <div className="disc-stage edited">
              <span className="disc-stage-tag">{l("Đã edit", "Edited", "编辑后")}</span>
              <LocalStage key={editedPath} path={editedPath} />
            </div>
          )}
        </div>

        <aside className="disc-side">
          <header>
            <span>
              {index + 1} / {total}
            </span>
            <button className="icon-button" onClick={onClose} title={l("Đóng (Esc)", "Close (Esc)", "关闭 (Esc)")}>
              <X size={16} />
            </button>
          </header>

          <VideoInfo video={video} />
          {video.already_used && <span className="disc-tag used">{l("Đã dùng", "Used", "已使用")}</span>}

          <div className="disc-side-actions">
            {!compare && !editing && (
              <button className={`disc-pick-button${posting ? " on" : ""}`} aria-pressed={posting} onClick={() => setPosting((open) => !open)}>
                <Send size={15} /> {l("Đăng ngay", "Publish now", "立即发布")}
              </button>
            )}
            {onAutoEdit && (
              <button className="primary-button disc-edit-button" disabled={busy} onClick={onAutoEdit}>
                <Wand2 size={15} /> {l("Dịch video tự động", "Auto translate", "自动翻译视频")}
                {editCount > 1 && ` (${editCount} video)`}
              </button>
            )}
            {full && <small>{l(`Đã chọn đủ ${maxPicked} video.`, `${maxPicked} videos selected, the most allowed.`, `已达上限 ${maxPicked} 个。`)}</small>}
            <div className="disc-side-steps">
              <button className="small-button" disabled={index <= 0} onClick={() => onStep(-1)}>
                <ChevronUp size={14} /> {l("Trước", "Previous", "上一个")}
              </button>
              <button className="small-button" disabled={index >= total - 1} onClick={() => onStep(1)}>
                {l("Sau", "Next", "下一个")} <ChevronDown size={14} />
              </button>
            </div>
            <button className="small-button" onClick={onOpenExternal}>
              <ExternalLink size={13} /> {l("Mở trên Douyin", "Open on Douyin", "在抖音打开")}
            </button>
          </div>

          <ul className="disc-keys">
            <li>
              <kbd>↑</kbd>
              <kbd>↓</kbd> {l("lướt video", "browse videos", "滑动视频")}
            </li>
            <li>
              <kbd>Space</kbd> {l("chọn / bỏ chọn", "select / unselect", "选择/取消")}
            </li>
            <li>
              <kbd>Esc</kbd> {l("đóng", "close", "关闭")}
            </li>
          </ul>
        </aside>
        {publishing && (
          <PublishColumn
            key={compare ? editedPath : video.aweme_id}
            // A kept copy is published as the file it is; otherwise the video is downloaded first.
            path={compare ? editedPath : localPath}
            videoId={video.aweme_id}
            shape={{ width: video.width, height: video.height, seconds: video.duration_s }}
            description={video.desc_vi || video.desc}
            onOpenQueue={props.onOpenQueue}
          />
        )}
        </>
        )}
      </section>
    </div>
  );
}
