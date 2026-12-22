import { CalendarClock, CheckCircle2, ChevronRight, CircleAlert, History, LoaderCircle, UserRound } from "lucide-react";
import type { ReactNode } from "react";
import { formatDateTime } from "../../shared/api/client";
import { formatCountdown, friendlyJobError, isRetryWaiting, useMediaUrl, useNow } from "../../shared/components/JobCells";
import { PlatformLogo, PLATFORM_NAME } from "../../shared/components/PlatformLogo";
import { ProfileAvatar } from "../../shared/components/ProfileAvatar";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import type { Job, PlatformKey, PublisherProfile } from "../../shared/types";

const ROWS = 5;

const time = (value?: string) => Date.parse(value || "") || 0;

function Thumb({ job }: { job: Job }) {
  const cover = useMediaUrl(job, "thumbnail", true);
  return <span className="ps-thumb">{cover && <img src={cover} alt="" loading="lazy" />}</span>;
}

function Card({ icon, title, count, more, onMore, children }: { icon: ReactNode; title: string; count?: number; more?: string; onMore?(): void; children: ReactNode }) {
  return (
    <section className="ps-card" aria-label={title}>
      <header>
        {icon}
        <h3>{title}</h3>
        {Boolean(count) && <b className="mono">{count}</b>}
        {more && onMore && (
          <button type="button" onClick={onMore}>
            {more}
            <ChevronRight size={13} aria-hidden="true" />
          </button>
        )}
      </header>
      {children}
    </section>
  );
}

/** What the Publish tab shows under the drop area while no video is chosen: what is next, what went out, who can post. */
export function PublishStart({ profiles, onOpenQueue, onOpenProfiles }: { profiles: PublisherProfile[]; onOpenQueue?(): void; onOpenProfiles?(): void }) {
  const { l } = useI18n();
  const now = useNow();
  const queue = usePolling<{ jobs: Job[]; total: number }>("/api/publisher/jobs?limit=500", 5_000);
  const jobs = queue.data?.jobs || [];
  const names = Object.fromEntries(profiles.map((profile) => [profile.id, profile]));
  const waiting = jobs.filter((job) => !["completed", "cancelled", "ignored", "unscheduled"].includes(job.status) && !job.status.startsWith("failed"));
  const next = [...waiting].sort((a, b) => Number(b.active || false) - Number(a.active || false) || time(a.scheduled_at) - time(b.scheduled_at));
  const past = jobs
    .filter((job) => job.status === "completed" || job.status.startsWith("failed"))
    .sort((a, b) => time(b.updated_at) - time(a.updated_at));
  const today = new Date().toDateString();
  const postedToday = (profileId: string) =>
    jobs
      .filter((job) => job.profile_id === profileId)
      .filter((job) => Object.values(job.platforms || {}).some((state) => state.status === "success" && new Date(state.updated_at || 0).toDateString() === today)).length;

  const row = (job: Job, right: ReactNode, note?: string) => (
    <li key={`${job.profile_id}:${job.video_id}`}>
      <Thumb job={job} />
      <div className="ps-main">
        <strong title={job.caption}>{job.caption?.trim() || l("Chưa có mô tả", "No caption yet", "尚无文案")}</strong>
        <span className="ps-sub">
          <em>{names[job.profile_id]?.name || `P${job.profile_id}`}</em>
          {(job.enabled_platforms || []).map((platform) => (
            <PlatformLogo key={platform} platform={platform} size={12} />
          ))}
        </span>
        {note && <small title={note}>{note}</small>}
      </div>
      {right}
    </li>
  );

  return (
    <div className="ps-grid">
      <Card icon={<CalendarClock size={15} />} title={l("Sắp đăng", "Coming up", "即将发布")} count={next.length} more={l("Hàng đợi", "Queue", "队列")} onMore={onOpenQueue}>
        {next.length ? (
          <ul>
            {next.slice(0, ROWS).map((job) =>
              row(
                job,
                job.active || !job.scheduled_at || isRetryWaiting(job) ? (
                  <span className="ps-when run">
                    <LoaderCircle size={12} className="spin" aria-hidden="true" />
                    {l("Đang chạy", "Running", "进行中")}
                  </span>
                ) : (
                  <span className="ps-when">
                    <b className="mono">{formatDateTime(job.scheduled_at)}</b>
                    {formatCountdown(job.scheduled_at, now, l)}
                  </span>
                ),
                job.status === "scheduled" ? friendlyJobError(job.last_error, l) : "",
              ),
            )}
          </ul>
        ) : (
          <p className="ps-empty">{l("Chưa có bài nào đang chờ. Thêm video ở trên để bắt đầu.", "Nothing is waiting. Add a video above to start.", "暂无等待发布的内容。请在上方添加视频。")}</p>
        )}
      </Card>

      <Card icon={<History size={15} />} title={l("Gần đây", "Recent", "最近")} more={l("Xem tất cả", "See all", "查看全部")} onMore={onOpenQueue}>
        {past.length ? (
          <ul>
            {past.slice(0, ROWS).map((job) => {
              const failed = job.status.startsWith("failed");
              return row(
                job,
                <span className={`ps-when ${failed ? "bad" : "ok"}`}>
                  <b>
                    {failed ? <CircleAlert size={12} aria-hidden="true" /> : <CheckCircle2 size={12} aria-hidden="true" />}
                    {failed ? l("Lỗi", "Failed", "失败") : l("Đã đăng", "Published", "已发布")}
                  </b>
                  {formatDateTime(job.updated_at)}
                </span>,
              );
            })}
          </ul>
        ) : (
          <p className="ps-empty">{l("Bài đã đăng sẽ hiện ở đây.", "Published posts appear here.", "已发布的内容会显示在这里。")}</p>
        )}
      </Card>

      <Card icon={<UserRound size={15} />} title={l("Hồ sơ", "Profiles", "配置文件")} count={profiles.length} more={l("Quản lý", "Manage", "管理")} onMore={onOpenProfiles}>
        {profiles.length ? (
          <ul className="ps-profiles">
            {profiles.map((profile) => {
              const posted = postedToday(profile.id);
              return (
                <li key={profile.id}>
                  <ProfileAvatar id={profile.id} name={profile.name} avatar={profile.avatar} size={28} />
                  <div className="ps-main">
                    <strong>{profile.name}</strong>
                    <span className="ps-sub">
                      {(Object.entries(profile.platforms) as [PlatformKey, boolean][])
                        .filter(([, on]) => on)
                        .map(([platform]) => {
                          const check = profile.readiness?.[platform];
                          const tone = check?.ready ? "ok" : ["login_required", "attention"].includes(String(check?.status)) ? "bad" : "";
                          return (
                            <i key={platform} className={`ps-plat ${tone}`} title={`${PLATFORM_NAME[platform]}: ${check?.message || l("Chưa kiểm tra", "Not checked", "未检查")}`}>
                              <PlatformLogo platform={platform} size={13} />
                            </i>
                          );
                        })}
                      {!profile.available && <em>{profile.reason}</em>}
                    </span>
                  </div>
                  {posted > 0 && <span className="ps-today">{l(`Hôm nay ${posted} bài`, `${posted} today`, `今天 ${posted} 条`)}</span>}
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="ps-empty">{l("Chưa có hồ sơ. Tạo hồ sơ và đăng nhập tài khoản trước khi đăng.", "No profiles yet. Create one and sign in before publishing.", "还没有配置文件。请先创建并登录账号。")}</p>
        )}
      </Card>
    </div>
  );
}
