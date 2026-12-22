import { MonitorPlay, Send } from "lucide-react";
import { useCallback, useState } from "react";
import { EmptyState, SkeletonRows } from "../../shared/components/Common";
import { PLATFORM_KEYS } from "../../shared/components/JobCells";
import { PlatformLogo } from "../../shared/components/PlatformLogo";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import type { PlatformKey } from "../../shared/types";
import { LiveLarge, PLATFORM_NAMES, ShotMessage, stateLabel, type LiveShot } from "./liveShots";
import "./publishing.css";
import "./live-wall.css";

const order = (shot: LiveShot) => PLATFORM_KEYS.indexOf(shot.platform as PlatformKey);

/** One group per profile, platforms always in the same order, so a screen never jumps while you watch it. */
function byProfile(shots: LiveShot[]): [string, LiveShot[]][] {
  const groups = new Map<string, LiveShot[]>();
  for (const shot of shots) groups.set(shot.profile_id, [...(groups.get(shot.profile_id) ?? []), shot]);
  return [...groups]
    .sort(([a], [b]) => a.localeCompare(b, undefined, { numeric: true }))
    .map(([id, group]) => [id, group.sort((a, b) => order(a) - order(b))]);
}

function Screen({ shot, onEnlarge }: { shot: LiveShot; onEnlarge(): void }) {
  const { l } = useI18n();
  const name = PLATFORM_NAMES[shot.platform] ?? shot.platform;
  const total = shot.total_steps ?? 7;
  return (
    <article className="wall-screen" data-status={shot.status} data-level={shot.level}>
      <header>
        <PlatformLogo platform={shot.platform as PlatformKey} size={15} />
        <b>{name}</b>
        <span className="live-state">{stateLabel(shot, l)}</span>
      </header>
      <button
        type="button"
        className="wall-picture"
        disabled={!shot.image}
        onClick={onEnlarge}
        aria-label={l(`Phóng to ảnh ${name}`, `Enlarge the ${name} picture`, `放大 ${name} 截图`)}
      >
        {shot.image ? <img src={shot.image} alt="" /> : <MonitorPlay size={26} />}
      </button>
      <div className="wall-progress" aria-hidden="true">
        <i style={{ width: `${shot.status === "running" ? Math.min(100, (shot.step / total) * 100) : 100}%` }} />
      </div>
      <div className="wall-note">
        <ShotMessage shot={shot} />
      </div>
    </article>
  );
}

/** The Screens tab: every upload running now, side by side. Being open is what keeps their pictures fresh. */
export default function LiveWallPage({ onOpenPublish }: { onOpenPublish(): void }) {
  const { l } = useI18n();
  const live = usePolling<{ shots: LiveShot[] }>("/api/publisher/live?wall=true", 2_000);
  const [enlarged, setEnlarged] = useState("");
  const closeLarge = useCallback(() => setEnlarged(""), []);

  const shots = live.data?.shots ?? [];
  const running = shots.filter((shot) => shot.status === "running").length;
  const groups = byProfile(shots);
  const large = shots.find((shot) => shot.name === enlarged);
  if (enlarged && live.data && !large) setEnlarged("");

  return (
    <div className="page-stack publish-page">
      <section className="pq wall">
        <header className="pq-toolbar">
          <div className="pq-heading">
            <h2 className="pq-title">{l("Màn hình đang đăng", "Publishing screens", "发布屏幕")}</h2>
            {running > 0 && (
              <span className="pq-count">{l(`${running} đang chạy`, `${running} running`, `${running} 个进行中`)}</span>
            )}
          </div>
        </header>
        {!live.data ? (
          live.error ? <EmptyState error message={live.error} /> : <SkeletonRows />
        ) : !shots.length ? (
          <div className="wall-empty">
            <MonitorPlay size={30} aria-hidden="true" />
            <strong>{l("Chưa có bài nào đang đăng", "Nothing is being published", "当前没有发布任务")}</strong>
            <p>
              {l(
                "Khi Relay đăng bài, màn hình của từng nền tảng sẽ hiện ở đây.",
                "While Relay publishes, the screen of each platform shows here.",
                "Relay 发布时，各平台的屏幕会显示在这里。",
              )}
            </p>
            <button type="button" className="pc-add" onClick={onOpenPublish}>
              <Send size={14} />
              {l("Mở Đăng bài", "Open Publish", "打开发布")}
            </button>
          </div>
        ) : (
          groups.map(([profileId, group]) => (
            <section className="wall-group" key={profileId}>
              <h3>
                {l("Hồ sơ", "Profile", "配置")} {profileId}
              </h3>
              <div className={`wall-grid${group.length === 1 ? " single" : group.length > 3 ? " many" : ""}`}>
                {group.map((shot) => (
                  <Screen key={shot.name} shot={shot} onEnlarge={() => setEnlarged(shot.name)} />
                ))}
              </div>
            </section>
          ))
        )}
      </section>
      {large && <LiveLarge key={large.name} listed={large} onClose={closeLarge} />}
    </div>
  );
}
