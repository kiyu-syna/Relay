import { ChevronDown, ChevronRight, Play, Square } from "lucide-react";
import { Fragment, useState } from "react";
import { request } from "../../shared/api/client";
import { EmptyState, Section, SkeletonRows, StatusPill } from "../../shared/components/Common";
import { PLATFORM_NAME, PlatformLogo, SourceLogo } from "../../shared/components/PlatformLogo";
import { ProfileAvatar } from "../../shared/components/ProfileAvatar";
import VideoQueueSection from "../../shared/components/VideoQueueSection";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import type {
  PlatformKey,
  ProfileConfig,
  ProfileSummary,
  RuntimeProfileState,
  RuntimeSnapshot,
} from "../../shared/types";
import { SOURCE_PLATFORM_NAME, SOURCE_PLATFORMS, type SourcePlatform } from "../profiles/utils";
import { SeenStateModal } from "./components/TrackingModals";

function isSourcePlatform(value: string): value is SourcePlatform {
  return (SOURCE_PLATFORMS as string[]).includes(value);
}
import "./tracking.css";

function runtimeTone(status: string) {
  if (status === "running") return "success" as const;
  if (status === "starting") return "info" as const;
  if (status === "degraded") return "warning" as const;
  if (status === "stopping") return "warning" as const;
  if (status === "error") return "danger" as const;
  return "neutral" as const;
}

function runtimeLabel(
  state: RuntimeProfileState | undefined,
  runningFallback: boolean,
  l: (vi: string, en: string, zh: string) => string,
) {
  if (!state) return runningFallback ? l("Đang xử lý", "Processing", "处理中") : l("Sẵn sàng", "Ready", "就绪");
  return (
    (
      {
        stopped: l("Sẵn sàng", "Ready", "就绪"),
        starting: l("Đang khởi động", "Starting", "正在启动"),
        running: l("Đang chạy", "Running", "运行中"),
        degraded: l("Có nguồn lỗi", "Degraded", "部分来源异常"),
        stopping: l("Đang dừng", "Stopping", "正在停止"),
        error: l("Lỗi", "Error", "错误"),
      } as Record<string, string>
    )[state.status] || state.status
  );
}

function resourceTone(percent: number | undefined) {
  const value = Number(percent || 0);
  if (value > 85) return "danger";
  if (value >= 70) return "warning";
  return "normal";
}

function clock(value?: string) {
  if (!value) return "-";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleTimeString();
}

/** "3m 12s" style age of a timestamp, or "-". */
function age(value?: string) {
  if (!value) return "-";
  const seconds = Math.max(0, Math.round((Date.now() - new Date(value).getTime()) / 1000));
  if (Number.isNaN(seconds)) return "-";
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}

type Localize = (vi: string, en: string, zh: string) => string;

/** Memory in whole MB, or GB with one decimal from 1 GB up. */
function formatMemory(megabytes: number): string {
  return megabytes >= 1024 ? `${(megabytes / 1024).toFixed(1)} GB` : `${Math.round(megabytes)} MB`;
}

/** Time left until a running Profile scans its sources again: the last scan attempt plus its interval. */
function nextScanIn(state: RuntimeProfileState | undefined, intervalMinutes: number, l: Localize): string {
  if (!state?.active) return "-";
  if (state.current_source) return l("Đang quét", "Scanning", "正在扫描");
  const attempts = Object.values(state.source_health || {})
    .map((item) => new Date(item.last_attempt_at).getTime())
    .filter((time) => Number.isFinite(time));
  if (!attempts.length || !intervalMinutes) return "-";
  const seconds = Math.round((Math.max(...attempts) + intervalMinutes * 60_000 - Date.now()) / 1000);
  if (seconds <= 0) return l("Sắp quét", "Due now", "即将扫描");
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, "0")}s`;
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}

function Stat({ label, value, tone, title }: { label: string; value: string; tone?: string; title?: string }) {
  return (
    <div className={`ops-stat ${tone || ""}`} title={title}>
      <small>{label}</small>
      <b>{value}</b>
    </div>
  );
}

function ProfileDetail({ state, l }: { state: RuntimeProfileState | undefined; l: Localize }) {
  if (!state) {
    return (
      <div className="detail-empty">
        {l(
          "Hồ sơ chưa chạy: chưa có dữ liệu thời gian chạy.",
          "Profile has not run yet: no runtime data.",
          "配置文件尚未运行：暂无运行数据。",
        )}
      </div>
    );
  }
  const sources = Object.values(state.source_health || {});
  const resources = state.resources;
  const rows: Array<[string, string]> = [
    [l("Trạng thái", "Status", "状态"), `${state.status}${state.message ? ` · ${state.message}` : ""}`],
    [
      l("Chạy từ", "Running since", "启动于"),
      state.started_at ? `${clock(state.started_at)} (${age(state.started_at)})` : "-",
    ],
    [
      l("Quét OK gần nhất", "Last good scan", "最近成功扫描"),
      state.last_successful_scan_at
        ? `${clock(state.last_successful_scan_at)} (${age(state.last_successful_scan_at)} ${l("trước", "ago", "前")})`
        : "-",
    ],
    [l("Đang quét", "Scanning", "正在扫描"), state.current_source || "-"],
    [
      l("Nguồn", "Sources", "来源"),
      `${state.healthy_source_count}/${state.source_count} ${l("ổn", "healthy", "正常")} · ${state.failing_source_count} ${l("lỗi", "failing", "异常")}`,
    ],
    [
      l("Trình duyệt", "Browser", "浏览器"),
      resources
        ? `${resources.browser_provider || "-"} · PID ${resources.browser_pids?.join(", ") || "-"} · ${resources.process_count} ${l("tiến trình", "processes", "进程")}`
        : "-",
    ],
    [
      l("Tài nguyên", "Resources", "资源"),
      resources ? `${formatMemory(resources.ram_mb)} · CPU ${Math.round(resources.cpu_percent)}%` : "-",
    ],
  ];
  return (
    <div className="detail-grid">
      <dl className="detail-kv">
        {rows.map(([key, value]) => (
          <Fragment key={key}>
            <dt>{key}</dt>
            <dd>{value}</dd>
          </Fragment>
        ))}
        {state.last_error && (
          <>
            <dt>{l("Lỗi cuối", "Last error", "最后错误")}</dt>
            <dd className="danger-text">{state.last_error}</dd>
          </>
        )}
      </dl>
      <div className="detail-sources">
        <table>
          <thead>
            <tr>
              <th>{l("Nguồn", "Source", "来源")}</th>
              <th>{l("Quét gần nhất", "Last attempt", "最近尝试")}</th>
              <th>{l("Thành công", "Last success", "最近成功")}</th>
              <th>{l("Lỗi liên tiếp", "Consecutive failures", "连续失败")}</th>
              <th>{l("Lỗi cuối", "Last error", "最后错误")}</th>
            </tr>
          </thead>
          <tbody>
            {sources.length === 0 && (
              <tr>
                <td colSpan={5} className="detail-empty">
                  {l("Chưa có dữ liệu theo nguồn.", "No per-source data yet.", "暂无按来源数据。")}
                </td>
              </tr>
            )}
            {sources.map((source) => (
              <tr key={source.source_key}>
                <td className="mono">
                  <span className="source-label">
                    {isSourcePlatform(source.platform) && <SourceLogo platform={source.platform} size={12} />}
                    {source.label}
                  </span>
                </td>
                <td className="mono">{clock(source.last_attempt_at)}</td>
                <td className="mono">{clock(source.last_success_at)}</td>
                <td className={`mono ${source.consecutive_failures ? "danger-text" : ""}`}>
                  {source.consecutive_failures}
                </td>
                <td className="detail-error" title={source.last_error}>
                  {source.last_error || "-"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function TrackingPage() {
  const { l } = useI18n();
  const profiles = usePolling<{ profiles: ProfileSummary[] }>("/api/profiles", 5000);
  const runtime = usePolling<RuntimeSnapshot>("/api/runtime", 1500);
  const [busyAction, setBusyAction] = useState("");
  const [actionError, setActionError] = useState("");
  const [seenProfile, setSeenProfile] = useState<ProfileSummary | null>(null);
  const [togglingPlatform, setTogglingPlatform] = useState("");

  /** Turn one publishing platform of a Profile on or off, saving it right away. */
  async function togglePlatform(profile: ProfileSummary, platform: PlatformKey) {
    const key = `${profile.id}:${platform}`;
    setTogglingPlatform(key);
    setActionError("");
    try {
      const latest = await request<{ profile: ProfileConfig }>(`/api/profiles/${encodeURIComponent(profile.id)}`);
      const enabled = latest.profile[platform]?.enabled === true;
      await request(`/api/profiles/${encodeURIComponent(profile.id)}`, {
        method: "PUT",
        body: {
          profile: { ...latest.profile, [platform]: { ...(latest.profile[platform] || {}), enabled: !enabled } },
        },
      });
      await profiles.refresh();
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setTogglingPlatform("");
    }
  }

  async function runtimeAction(path: string, actionKey: string) {
    setBusyAction(actionKey);
    setActionError("");
    try {
      await request(path, { method: "POST" });
      await Promise.all([runtime.refresh(), profiles.refresh()]);
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusyAction("");
    }
  }

  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  function toggleExpanded(id: string) {
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }
  // Every Profile that follows at least one channel.
  const listedProfiles = (profiles.data?.profiles || []).filter((profile) => profile.source_count > 0);
  const listedIds = new Set(listedProfiles.map((profile) => profile.id));
  const activeCount = runtime.data?.active_profile_ids.length || 0;
  const startableCount =
    profiles.data?.profiles.filter((profile) => profile.enabled && profile.enabled_source_count > 0).length || 0;
  const systemResources = runtime.data?.resources?.system;
  const runtimeProfiles = Object.values(runtime.data?.profiles || {});
  const sourceTotal = runtimeProfiles.reduce((sum, item) => sum + (item.source_count || 0), 0);
  const sourceHealthy = runtimeProfiles.reduce((sum, item) => sum + (item.healthy_source_count || 0), 0);
  const queueTotal = (profiles.data?.profiles || []).reduce((sum, item) => sum + (item.queue_count || 0), 0);
  const errorTotal = (profiles.data?.profiles || []).reduce((sum, item) => sum + (item.error_count || 0), 0);
  const ramTone = resourceTone(systemResources?.ram_percent);
  const workload = runtime.data?.resources?.workload || {};
  const workloadLabel = (key: string, label: string) => {
    const item = workload[key];
    return item
      ? `${label} ${item.active_count}/${item.limit}${item.waiting_count ? ` (+${item.waiting_count} ${l("chờ", "waiting", "等待")})` : ""}`
      : "";
  };

  return (
    <div className="page-stack">
      <div className="ops-strip">
        <Stat
          label={l("Hồ sơ chạy", "Profiles running", "运行中")}
          value={`${activeCount}/${startableCount}`}
          tone={activeCount ? "good" : ""}
        />
        <Stat
          label={l("Nguồn ổn", "Sources healthy", "来源正常")}
          value={`${sourceHealthy}/${sourceTotal}`}
          tone={sourceTotal && sourceHealthy < sourceTotal ? "warn" : ""}
        />
        <Stat label={l("Hàng đợi", "Queue", "队列")} value={String(queueTotal)} />
        <Stat label={l("Lỗi", "Errors", "错误")} value={String(errorTotal)} tone={errorTotal ? "bad" : ""} />
        <Stat
          label="CPU"
          value={`${Math.round(systemResources?.cpu_percent ?? 0)}%`}
          tone={resourceTone(systemResources?.cpu_percent) === "normal" ? "" : "warn"}
        />
        <Stat
          label="RAM"
          value={`${Math.round(systemResources?.ram_percent ?? 0)}%`}
          tone={ramTone === "normal" ? "" : "warn"}
          title={systemResources?.ram_used_mb ? `${systemResources.ram_used_mb} MB` : undefined}
        />
        <Stat
          label={l("Tác vụ nền", "Workload", "后台任务")}
          value={
            [
              workloadLabel("download", l("Tải", "DL", "下载")),
              workloadLabel("ffmpeg", "FF"),
              workloadLabel("upload", l("Đăng", "Pub", "发布")),
            ]
              .filter(Boolean)
              .join(" · ") || "-"
          }
        />
      </div>
      <Section
        title={l("Danh sách hồ sơ Theo dõi kênh", "Channel tracking profiles", "频道跟踪配置文件列表")}
        action={
          <div className="inline-actions">
            <button
              className="small-button success"
              disabled={Boolean(busyAction) || startableCount === 0 || activeCount >= startableCount}
              onClick={() => void runtimeAction("/api/runtime/start-all", "start-all")}
              title={l("Bắt đầu tất cả hồ sơ đang bật", "Start all enabled Profiles", "启动所有已启用的配置文件")}
            >
              <Play size={14} />
              {l("Bắt đầu tất cả", "Start all", "全部启动")}
            </button>
            <button
              className="small-button danger"
              disabled={Boolean(busyAction) || activeCount === 0}
              onClick={() => void runtimeAction("/api/runtime/stop-all", "stop-all")}
              title={l(
                "Dừng và đóng cửa sổ của tất cả hồ sơ",
                "Stop and close all Profile windows",
                "停止并关闭所有配置文件窗口",
              )}
            >
              <Square size={13} />
              {l("Dừng tất cả", "Stop all", "全部停止")}
            </button>
          </div>
        }
      >
        {actionError && <div className="action-error">{actionError}</div>}
        {profiles.loading && !profiles.data ? (
          <SkeletonRows />
        ) : profiles.error && !profiles.data ? (
          <EmptyState error message={profiles.error} />
        ) : (
          <div className="table-wrap">
            <table className="grid-table">
              <thead>
                <tr>
                  <th className="expand-col" />
                  <th>{l("Hồ sơ", "Profile", "配置文件")}</th>
                  <th>{l("Nguồn", "Sources", "来源")}</th>
                  <th>{l("Nền tảng đăng", "Publishing platforms", "发布平台")}</th>
                  <th>{l("Chu kỳ", "Interval", "周期")}</th>
                  <th>{l("Nguồn lỗi", "Failing sources", "异常来源")}</th>
                  <th>{l("Quét OK gần nhất", "Last OK scan", "最近成功扫描")}</th>
                  <th>{l("Quét lại sau", "Next scan in", "下次扫描")}</th>
                  <th>{l("Thời gian chạy", "Uptime", "运行时间")}</th>
                  <th>{l("Tiến trình", "Processes", "进程")}</th>
                  <th>RAM</th>
                  <th>CPU</th>
                  <th>{l("Thao tác", "Actions", "操作")}</th>
                </tr>
              </thead>
              <tbody>
                {listedProfiles.map((profile) => {
                  const state = runtime.data?.profiles[profile.id];
                  const active = state?.active ?? profile.running;
                  const stopping = state?.status === "stopping";
                  const hasNoSources = !active && profile.enabled_source_count === 0;
                  const actionKey = `${active ? "stop" : "start"}-${profile.id}`;
                  const open = expanded.has(profile.id);
                  return (
                    <Fragment key={profile.id}>
                      <tr className={open ? "expanded" : ""}>
                        <td className="expand-col">
                          <button
                            className="row-toggle"
                            onClick={() => toggleExpanded(profile.id)}
                            aria-expanded={open}
                            title={l("Xem chi tiết hồ sơ", "Show profile details", "查看详情")}
                          >
                            {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                          </button>
                        </td>
                        <td>
                          <div className="profile-cell">
                            <ProfileAvatar id={profile.id} name={profile.name} avatar={profile.avatar} size={24} />
                            <b>{profile.id}</b>
                            <span>{profile.name}</span>
                          </div>
                        </td>
                        <td>
                          {(() => {
                            const used = SOURCE_PLATFORMS.filter((platform) => profile.source_platforms?.[platform]);
                            // One platform: its name beside the count. Several: compact logo + count chips.
                            return (
                              <div className="source-chips">
                                {used.map((platform) => (
                                  <span
                                    key={platform}
                                    className="source-chip"
                                    title={`${profile.source_platforms?.[platform]} ${SOURCE_PLATFORM_NAME[platform]}`}
                                  >
                                    <SourceLogo platform={platform} size={12} />
                                    <b>{profile.source_platforms?.[platform]}</b>
                                    {used.length === 1 && SOURCE_PLATFORM_NAME[platform]}
                                  </span>
                                ))}
                              </div>
                            );
                          })()}
                        </td>
                        <td>
                          <div
                            className="platform-toggles"
                            role="group"
                            aria-label={l("Nền tảng đăng", "Publishing platforms", "发布平台")}
                          >
                            {(["tiktok", "youtube", "facebook", "x", "instagram", "threads"] as PlatformKey[]).map((platform) => {
                              const on = profile.platforms[platform];
                              return (
                                <button
                                  key={platform}
                                  type="button"
                                  role="switch"
                                  aria-checked={on}
                                  className={`platform-toggle ${platform} ${on ? "on" : "off"}`}
                                  disabled={togglingPlatform === `${profile.id}:${platform}`}
                                  onClick={() => void togglePlatform(profile, platform)}
                                  title={
                                    on
                                      ? l(
                                          `Đang đăng lên ${PLATFORM_NAME[platform]} - bấm để tắt`,
                                          `Publishing to ${PLATFORM_NAME[platform]} - click to turn off`,
                                          `正在发布到 ${PLATFORM_NAME[platform]} - 点击关闭`,
                                        )
                                      : l(
                                          `Không đăng lên ${PLATFORM_NAME[platform]} - bấm để bật`,
                                          `Not publishing to ${PLATFORM_NAME[platform]} - click to turn on`,
                                          `不发布到 ${PLATFORM_NAME[platform]} - 点击开启`,
                                        )
                                  }
                                >
                                  <PlatformLogo platform={platform} />
                                  {PLATFORM_NAME[platform]}
                                </button>
                              );
                            })}
                          </div>
                        </td>
                        <td className="mono">
                          {profile.check_interval_minutes} {l("phút", "min", "分钟")}
                        </td>
                        <td
                          className={`mono ${state?.failing_source_count ? "danger-text" : ""}`}
                          title={state?.last_error || ""}
                        >
                          {state ? `${state.failing_source_count || 0}/${state.source_count || 0}` : "-"}
                        </td>
                        <td className="mono" title={state?.last_successful_scan_at || ""}>
                          {state?.last_successful_scan_at
                            ? `${clock(state.last_successful_scan_at)} (${age(state.last_successful_scan_at)})`
                            : "-"}
                        </td>
                        <td className="mono" title={state?.current_source || ""}>
                          {nextScanIn(state, profile.check_interval_minutes, l)}
                        </td>
                        <td className="mono" title={state?.started_at || ""}>
                          {active && state?.started_at ? age(state.started_at) : "-"}
                        </td>
                        <td
                          className="mono"
                          title={
                            state?.resources?.browser_pids?.length
                              ? `PID ${state.resources.browser_pids.join(", ")}`
                              : ""
                          }
                        >
                          {state?.resources?.process_count || "-"}
                        </td>
                        <td
                          className="resource-cell"
                          title={`${state?.resources?.process_count || 0} ${l("tiến trình trình duyệt", "browser processes", "个浏览器进程")}`}
                        >
                          {state?.resources?.process_count ? formatMemory(state.resources.ram_mb) : "-"}
                        </td>
                        <td className="resource-cell">
                          {state?.resources?.process_count ? `${Math.round(state.resources.cpu_percent)}%` : "-"}
                        </td>
                        <td>
                          <div className="row-actions">
                            <button
                              className={`small-button ${active ? "danger" : "success"}`}
                              disabled={
                                Boolean(busyAction) ||
                                stopping ||
                                (!active && (!profile.enabled || profile.enabled_source_count === 0))
                              }
                              onClick={() =>
                                void runtimeAction(
                                  `/api/runtime/profiles/${encodeURIComponent(profile.id)}/${active ? "stop" : "start"}`,
                                  actionKey,
                                )
                              }
                              title={
                                active
                                  ? l(
                                      "Dừng và đóng cửa sổ hồ sơ",
                                      "Stop and close the Profile window",
                                      "停止并关闭配置文件窗口",
                                    )
                                  : !profile.enabled
                                    ? l(
                                        "Hồ sơ đang bị tắt trong cấu hình",
                                        "Profile is disabled in settings",
                                        "配置文件已在设置中禁用",
                                      )
                                    : profile.enabled_source_count === 0
                                      ? l(
                                          "Hồ sơ chưa có nguồn theo dõi đang bật",
                                          "Profile has no enabled tracking source",
                                          "配置文件没有已启用的跟踪来源",
                                        )
                                      : l("Bắt đầu theo dõi hồ sơ", "Start Profile tracking", "开始跟踪配置文件")
                              }
                            >
                              {active ? <Square size={13} /> : <Play size={14} />}
                              {active
                                ? l("Dừng", "Stop", "停止")
                                : hasNoSources
                                  ? l("Chưa có nguồn", "No source", "无来源")
                                  : state?.status === "error"
                                    ? l("Thử lại", "Retry", "重试")
                                    : l("Bắt đầu", "Start", "启动")}
                            </button>
                          </div>
                        </td>
                      </tr>
                      {open && (
                        <tr className="detail-row">
                          <td colSpan={13}>
                            <ProfileDetail state={state} l={l} />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <VideoQueueSection
        title={l("Hàng đợi đăng video", "Publish queue", "发布队列")}
        profileFilter={(profileId) => listedIds.has(profileId)}
        onChanged={profiles.refresh}
        showFilters
        hidePublishCenter
      />
      {seenProfile && (
        <SeenStateModal
          profile={seenProfile}
          active={runtime.data?.profiles[seenProfile.id]?.active ?? seenProfile.running}
          onClose={() => setSeenProfile(null)}
        />
      )}
    </div>
  );
}
