import { ChevronDown, LayoutGrid, MonitorPlay } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import { LiveLarge, PLATFORM_NAMES, ShotMessage, stateLabel, type LiveShot } from "./liveShots";

const HIDDEN_KEY = "dyna-live-publish-hidden";

/** The corner view of uploads in progress: what each upload page looks like and the step it is on. */
export default function LivePublishWidget({ onOpenAll }: { onOpenAll?(): void }) {
  const { l } = useI18n();
  const listed = usePolling<{ shots: LiveShot[] }>("/api/publisher/live", 4_000).data?.shots;
  const shots = listed ?? [];
  const [hidden, setHidden] = useState(() => localStorage.getItem(HIDDEN_KEY) === "1");
  const [enlarged, setEnlarged] = useState("");

  const closeLarge = useCallback(() => setEnlarged(""), []);
  // Once the enlarged upload is gone, forget it: a later upload of the same profile must not open by itself.
  const enlargedGone = Boolean(enlarged && listed && !listed.some((shot) => shot.name === enlarged));
  useEffect(() => {
    if (enlargedGone) setEnlarged("");
  }, [enlargedGone]);

  if (!shots.length) return null;

  function hide(value: boolean) {
    setHidden(value);
    localStorage.setItem(HIDDEN_KEY, value ? "1" : "0");
  }

  const running = shots.filter((shot) => shot.status === "running").length;
  const title = running
    ? l(`Đang đăng (${running})`, `Publishing (${running})`, `正在发布 (${running})`)
    : l("Vừa đăng xong", "Publishing finished", "发布已结束");
  const large = shots.find((shot) => shot.name === enlarged);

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
          {onOpenAll && (
            <button
              type="button"
              onClick={onOpenAll}
              aria-label={l("Xem tất cả màn hình", "See every screen", "查看所有屏幕")}
              title={l("Xem tất cả màn hình", "See every screen", "查看所有屏幕")}
            >
              <LayoutGrid size={15} />
            </button>
          )}
          <button type="button" onClick={() => hide(true)} aria-label={l("Thu nhỏ", "Minimise", "最小化")}>
            <ChevronDown size={16} />
          </button>
        </header>
        <ul>
          {shots.map((shot) => {
            const name = PLATFORM_NAMES[shot.platform] ?? shot.platform;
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
                  <p className="live-state">{stateLabel(shot, l)}</p>
                  <ShotMessage shot={shot} />
                  <small>{l(`${shot.seconds_old} giây trước`, `${shot.seconds_old}s ago`, `${shot.seconds_old} 秒前`)}</small>
                </div>
              </li>
            );
          })}
        </ul>
      </aside>
      {large && <LiveLarge key={large.name} listed={large} onClose={closeLarge} />}
    </>
  );
}
