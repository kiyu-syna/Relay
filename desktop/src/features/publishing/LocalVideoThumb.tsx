import { Film, Play, X } from "lucide-react";
import { useEffect, useState } from "react";
import { request } from "../../shared/api/client";
import { useI18n } from "../../shared/i18n";

const cache = new Map<string, string>();

/** URL of a local video for the player. The app only hands out the backend address and token through the job-media call, so
 * that URL is taken and pointed at the local-file route. */
export async function localVideoUrl(path: string): Promise<string> {
  const base = await window.dyna?.jobMediaUrl?.("0", "0", "video");
  if (!base) throw new Error("no-bridge");
  const url = new URL(base);
  url.pathname = "/api/local-media/video";
  url.searchParams.set("path", path);
  return url.toString();
}

function PlayerDialog({ path, onClose }: { path: string; onClose: () => void }) {
  const { l } = useI18n();
  const [src, setSrc] = useState("");
  const [error, setError] = useState(false);
  // Width over height. The window is made as wide as the video allows at the height there is.
  const [ratio, setRatio] = useState(9 / 16);
  useEffect(() => {
    localVideoUrl(path).then(setSrc).catch(() => setError(true));
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [path, onClose]);
  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="video-player-dialog"
        role="dialog"
        aria-modal="true"
        style={{ width: `min(94vw, 1500px, calc((100vh - 160px) * ${ratio}))` }}
        onMouseDown={(event) => event.stopPropagation()}
      >
        <header>
          <strong>{l("Xem video", "Watch video", "观看视频")}</strong>
          <div className="video-player-actions">
            <button className="icon-button" onClick={onClose} title={l("Đóng", "Close", "关闭")}>
              <X size={18} />
            </button>
          </div>
        </header>
        {error ? (
          <p className="action-error">{l("Không mở được video này.", "This video cannot be opened.", "无法打开此视频。")}</p>
        ) : (
          src && (
            <video
              src={src}
              controls
              autoPlay
              onError={() => setError(true)}
              onLoadedMetadata={(event) => {
                const { videoWidth, videoHeight } = event.currentTarget;
                if (videoWidth && videoHeight) setRatio(videoWidth / videoHeight);
              }}
            />
          )
        )}
      </section>
    </div>
  );
}

/** A framed cover frame of a video that is about to be published (made by the backend with ffmpeg). */
export function LocalVideoThumb({ path, title, onOpen }: { path: string; title?: string; onOpen?: () => void }) {
  const [src, setSrc] = useState(cache.get(path) || "");
  const [failed, setFailed] = useState(false);
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    if (cache.has(path)) {
      setSrc(cache.get(path) || "");
      return;
    }
    let alive = true;
    setSrc("");
    setFailed(false);
    request<{ data_url: string }>("/api/local-media/thumbnail", { method: "POST", body: { path }, timeoutMs: 40_000 })
      .then((result) => {
        cache.set(path, result.data_url);
        if (alive) setSrc(result.data_url);
      })
      .catch(() => {
        if (alive) setFailed(true);
      });
    return () => {
      alive = false;
    };
  }, [path]);

  return (
    <>
      <button type="button" className="pc-thumb" title={title} onClick={() => (onOpen ? onOpen() : setPlaying(true))}>
        {src ? <img src={src} alt="" /> : <Film size={20} className={failed ? "" : "pc-thumb-wait"} />}
        <Play size={16} className="pc-thumb-play" />
      </button>
      {playing && <PlayerDialog path={path} onClose={() => setPlaying(false)} />}
    </>
  );
}
