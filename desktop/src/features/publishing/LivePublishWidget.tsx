import { ChevronDown, MonitorPlay, X } from "lucide-react";
import { useState } from "react";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import "./live-publish.css";

export interface LiveShot {
  name: string;
  platform: string;
  profile_id: string;
  step: number;
  message: string;
  level: string;
  status: "running" | "done" | "failed";
  seconds_old: number;
  image: string;
  error?: string;
  post_url?: string;
}

const PLATFORM_NAMES: Record<string, string> = { facebook: "Facebook", tiktok: "TikTok", youtube: "YouTube", x: "X", instagram: "Instagram", threads: "Threads" };
const HIDDEN_KEY = "dyna-live-publish-hidden";

/** The corner view of uploads in progress: what each upload page looks like and the step it is on. */
export default function LivePublishWidget() {
  const { l } = useI18n();
  const shots = usePolling<{ shots: LiveShot[] }>("/api/publisher/live", 4_000).data?.shots ?? [];
  const [hidden, setHidden] = useState(() => localStorage.getItem(HIDDEN_KEY) === "1");
  const [enlarged, setEnlarged] = useState("");

  if (!shots.length) return null;

  function hide(value: boolean) {
    setHidden(value);
    localStorage.setItem(HIDDEN_KEY, value ? "1" : "0");
  }

  const running = shots.filter((shot) => shot.status === "running").length;
  const title = running
    ? l(`Đang đăng (${running})`, `Publishing (${running})`, `正在发布 (${running})`)
    : l("Vừa đăng xong", "Publishing finished", "发布已结束");
  const large = shots.find((shot) => shot.name === enlarged && shot.image);

  if (hidden)
    return (
      <button type="button" className="live-fab" onClick={() => hide(false)}>
        <MonitorPlay size={16} />
        {title}
      </button>
    );

  return (
    <>
      <aside className="live-tray" aria-label={title}>
        <header>
          <h3>
            <MonitorPlay size={15} />
            {title}
          </h3>
          <button type="button" onClick={() => hide(true)} aria-label={l("Thu nhỏ", "Minimise", "最小化")}>
            <ChevronDown size={16} />
          </button>
        </header>
        <ul>
          {shots.map((shot) => {
            const name = PLATFORM_NAMES[shot.platform] ?? shot.platform;
            const state =
              shot.status === "done"
                ? l("Xong", "Done", "完成")
                : shot.status === "failed"
                  ? l("Không thành công", "Failed", "失败")
                  : shot.step
                    ? l(`Bước ${shot.step}/7`, `Step ${shot.step}/7`, `步骤 ${shot.step}/7`)
                    : l("Đang chuẩn bị", "Preparing", "准备中");
            return (
              <li key={shot.name} data-status={shot.status} data-level={shot.level}>
                <button
                  type="button"
                  className="live-thumb"
                  disabled={!shot.image}
                  onClick={() => setEnlarged(shot.name)}
                  aria-label={l(`Phóng to ảnh ${name}`, `Enlarge the ${name} picture`, `放大 ${name} 截图`)}
                >
                  {shot.image ? <img src={shot.image} alt="" /> : <MonitorPlay size={18} />}
                </button>
                <div>
                  <p>
                    <b>{name}</b> · {l("Hồ sơ", "Profile", "配置")} {shot.profile_id}
                  </p>
                  <p className="live-state">{state}</p>
                  <p className="live-message" title={shot.message}>
                    {(shot.status === "failed" ? shot.error || shot.message || l("Không nhận được lý do lỗi.", "No failure reason was recorded.", "未记录失败原因。") : shot.message).split(/(https?:\/\/[^\s<>"']+)/g).map((part, index) => /^https?:\/\//.test(part) ? (
                      <a key={index} href={part} title={part} target="_blank" rel="noreferrer" onClick={event => {
                        if (window.dyna?.openExternal) { event.preventDefault(); void window.dyna.openExternal(part); }
                      }}>{part}</a>
                    ) : part)}
                  </p>
                  {shot.status === "done" && shot.post_url && !shot.message.includes(shot.post_url) && <a className="live-post-link" href={shot.post_url} target="_blank" rel="noreferrer" onClick={event => {
                    if (window.dyna?.openExternal) { event.preventDefault(); void window.dyna.openExternal(shot.post_url!); }
                  }}>{l("Xem bài đăng", "View post", "查看帖子")}</a>}
                  <small>{l(`${shot.seconds_old} giây trước`, `${shot.seconds_old}s ago`, `${shot.seconds_old} 秒前`)}</small>
                </div>
              </li>
            );
          })}
        </ul>
      </aside>
      {large && (
        <div className="modal-backdrop live-large" onClick={() => setEnlarged("")}>
          <img src={large.image} alt={PLATFORM_NAMES[large.platform] ?? large.platform} />
          <button type="button" aria-label={l("Đóng", "Close", "关闭")}>
            <X size={18} />
          </button>
        </div>
      )}
    </>
  );
}
