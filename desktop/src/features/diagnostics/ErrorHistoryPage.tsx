import { Copy, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { request } from "../../shared/api/client";
import { EmptyState, Modal } from "../../shared/components/Common";
import { PLATFORM_NAME, PlatformLogo } from "../../shared/components/PlatformLogo";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import type { BrowserDiagnostic, BrowserDiagnosticHistory, PlatformKey } from "../../shared/types";
import "../tracking/tracking.css";
import "./errors.css";

const pad = (n: number, w = 2) => String(n).padStart(w, "0");

/** 2026-09-14 17:23:05.123 — fixed width so rows line up and sort by eye. */
function stamp(iso: string) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso || "-";
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function ago(iso: string) {
  const seconds = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (!Number.isFinite(seconds)) return "";
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h`;
  return `${Math.floor(seconds / 86400)}d`;
}

/** Short machine-readable class of an error, so similar failures group visually. */
function errorClass(message: string) {
  const text = message.toLowerCase();
  if (/timeout|quá thời gian|exceeded/.test(text)) return "TIMEOUT";
  if (/locator|selector|không tìm thấy|not found/.test(text)) return "ELEMENT";
  if (/đăng nhập|login|sign in|captcha|checkpoint/.test(text)) return "AUTH";
  if (/không xác nhận|confirm/.test(text)) return "NO_CONFIRM";
  if (/upload|tải lên|tải video/.test(text)) return "UPLOAD";
  if (/net::|network|connection|kết nối/.test(text)) return "NETWORK";
  return "ERROR";
}

function host(url: string) {
  try {
    const u = new URL(url);
    return u.host + u.pathname.replace(/\/$/, "");
  } catch {
    return url || "-";
  }
}

function PlatformTag({ platform }: { platform: string }) {
  const known = platform in PLATFORM_NAME;
  return (
    <span className="err-platform">
      {known && <PlatformLogo platform={platform as PlatformKey} size={14} />}
      {known ? PLATFORM_NAME[platform as PlatformKey] : platform.toUpperCase()}
    </span>
  );
}

export default function ErrorHistoryPage() {
  const { l } = useI18n();
  const history = usePolling<BrowserDiagnosticHistory>("/api/diagnostics/history?limit=200", 5000);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState("");
  const [selected, setSelected] = useState<BrowserDiagnostic | null>(null);
  const [image, setImage] = useState("");
  const [imageError, setImageError] = useState("");
  const [platformFilter, setPlatformFilter] = useState("all");
  const [query, setQuery] = useState("");
  const items = history.data?.items || [];

  const platforms = useMemo(() => Array.from(new Set(items.map((item) => item.platform))).sort(), [items]);
  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return items.filter(
      (item) =>
        (platformFilter === "all" || item.platform === platformFilter) &&
        (!needle ||
          `${item.error} ${item.profile_id} ${item.video_id} ${item.url} ${item.event_id}`.toLowerCase().includes(needle)),
    );
  }, [items, platformFilter, query]);
  const profileCount = new Set(items.map((item) => item.profile_id)).size;
  const last24h = items.filter((item) => Date.now() - new Date(item.occurred_at).getTime() < 86_400_000).length;

  async function open(item: BrowserDiagnostic) {
    setSelected(item);
    setImage("");
    setImageError("");
    if (!item.screenshot_available) return;
    try {
      const result = await request<{ data_url: string }>(
        `/api/diagnostics/history/${encodeURIComponent(item.event_id)}/screenshot`,
      );
      setImage(result.data_url);
    } catch (caught) {
      setImageError(caught instanceof Error ? caught.message : String(caught));
    }
  }

  async function clearAll() {
    if (
      !window.confirm(
        l("Xóa toàn bộ lịch sử lỗi và ảnh chụp?", "Delete all error history and screenshots?", "删除全部错误历史和截图？"),
      )
    ) {
      return;
    }
    setBusy(true);
    setActionError("");
    try {
      await request("/api/diagnostics/history", { method: "DELETE" });
      await history.refresh();
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  }

  async function remove(item: BrowserDiagnostic) {
    setActionError("");
    try {
      await request(`/api/diagnostics/history/${encodeURIComponent(item.event_id)}`, { method: "DELETE" });
      if (selected?.event_id === item.event_id) setSelected(null);
      await history.refresh();
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : String(caught));
    }
  }

  function copy(text: string) {
    void navigator.clipboard?.writeText(text).catch(() => undefined);
  }

  return (
    <div className="page-stack error-history">
      <div className="err-summary">
        <div className={`err-stat ${items.length ? "bad" : "ok"}`}>
          <small>{l("Tổng số lỗi", "Total errors", "错误总数")}</small>
          <b>{items.length}</b>
        </div>
        <div className="err-stat">
          <small>{l("24 giờ qua", "Last 24h", "近24小时")}</small>
          <b>{last24h}</b>
        </div>
        <div className="err-stat">
          <small>{l("Hồ sơ bị ảnh hưởng", "Profiles affected", "受影响配置文件")}</small>
          <b>{profileCount}</b>
        </div>
        <div className="err-stat">
          <small>{l("Lỗi gần nhất", "Latest error", "最近错误")}</small>
          <b className="mono">{items[0] ? `${ago(items[0].occurred_at)} ${l("trước", "ago", "前")}` : "-"}</b>
        </div>
      </div>

      <div className="err-panel">
        <div className="err-toolbar">
          <div className="err-chips" role="group" aria-label={l("Lọc theo nền tảng", "Filter by platform", "按平台筛选")}>
            <button className={platformFilter === "all" ? "on" : ""} onClick={() => setPlatformFilter("all")}>
              {l("Tất cả", "All", "全部")} <span>{items.length}</span>
            </button>
            {platforms.map((platform) => (
              <button
                key={platform}
                className={platformFilter === platform ? "on" : ""}
                onClick={() => setPlatformFilter(platform)}
              >
                <PlatformTag platform={platform} /> <span>{items.filter((item) => item.platform === platform).length}</span>
              </button>
            ))}
          </div>
          <input
            className="err-search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={l("Tìm theo lỗi, hồ sơ, video, URL…", "Search error, profile, video, URL…", "搜索错误、配置文件、视频、URL…")}
          />
          <button
            type="button"
            className="secondary-button"
            disabled={busy || !items.length}
            onClick={() => void clearAll()}
          >
            <Trash2 size={14} /> {l("Xóa lỗi", "Clear errors", "清除错误")}
          </button>
        </div>

        {actionError && <div className="action-error">{actionError}</div>}
        {history.error && !history.data ? (
          <EmptyState error message={history.error} />
        ) : !visible.length ? (
          <EmptyState
            message={items.length ? l("Không có lỗi khớp bộ lọc.", "No errors match the filter.", "没有符合筛选的错误。") : l("Chưa có lỗi nào.", "No errors yet.", "暂无错误。")}
          />
        ) : (
          <div className="table-wrap">
            <table className="err-table">
              <thead>
                <tr>
                  <th className="c-time">{l("Thời gian", "Time", "时间")}</th>
                  <th className="c-plat">{l("Nền tảng", "Platform", "平台")}</th>
                  <th className="c-prof">{l("Hồ sơ", "Profile", "配置文件")}</th>
                  <th className="c-vid">{l("Video ID", "Video ID", "视频 ID")}</th>
                  <th className="c-cls">{l("Loại", "Class", "类型")}</th>
                  <th>{l("Chi tiết lỗi", "Error detail", "错误详情")}</th>
                  <th className="c-img">{l("Ảnh", "Img", "图")}</th>
                  <th className="c-act" />
                </tr>
              </thead>
              <tbody>
                {visible.map((item) => {
                  const cls = errorClass(item.error);
                  return (
                    <tr key={item.event_id} onClick={() => void open(item)}>
                      <td className="mono">
                        {stamp(item.occurred_at)}
                        <small>{ago(item.occurred_at)} {l("trước", "ago", "前")}</small>
                      </td>
                      <td>
                        <PlatformTag platform={item.platform} />
                      </td>
                      <td className="mono">P{item.profile_id || "-"}</td>
                      <td className="mono err-trunc" title={item.video_id}>
                        {item.video_id || "-"}
                      </td>
                      <td>
                        <span className={`err-class ${cls.toLowerCase()}`}>{cls}</span>
                      </td>
                      <td className="err-msg" title={item.error}>
                        {item.error || l("Lỗi không xác định", "Unknown error", "未知错误")}
                        {item.url && <small className="mono">{host(item.url)}</small>}
                      </td>
                      <td className={item.screenshot_available ? "err-img yes" : "err-img"}>
                        {item.screenshot_available ? "●" : "–"}
                      </td>
                      <td className="c-act">
                        <button
                          className="row-delete"
                          onClick={(event) => {
                            event.stopPropagation();
                            void remove(item);
                          }}
                          title={l("Xóa lỗi này", "Delete this error", "删除此错误")}
                          aria-label={l("Xóa lỗi này", "Delete this error", "删除此错误")}
                        >
                          <Trash2 size={13} />
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {selected && (
        <Modal
          title={`${PLATFORM_NAME[selected.platform as PlatformKey] || selected.platform.toUpperCase()} · Profile ${selected.profile_id || "-"}`}
          onClose={() => setSelected(null)}
          className="diagnostic-image-modal"
        >
          <div className="err-detail">
            <dl className="err-kv">
              <dt>{l("Thời gian", "Time", "时间")}</dt>
              <dd className="mono">{stamp(selected.occurred_at)}</dd>
              <dt>Event ID</dt>
              <dd className="mono">{selected.event_id}</dd>
              <dt>{l("Loại", "Class", "类型")}</dt>
              <dd>
                <span className={`err-class ${errorClass(selected.error).toLowerCase()}`}>{errorClass(selected.error)}</span>
              </dd>
              <dt>{l("Video ID", "Video ID", "视频 ID")}</dt>
              <dd className="mono">{selected.video_id || "-"}</dd>
              <dt>URL</dt>
              <dd className="mono">{selected.url || "-"}</dd>
            </dl>
            <div className="err-block">
              <div className="err-block-head">
                {l("Thông báo lỗi", "Error message", "错误信息")}
                <button type="button" onClick={() => copy(selected.error)}>
                  <Copy size={12} /> {l("Sao chép", "Copy", "复制")}
                </button>
              </div>
              <pre>{selected.error || "-"}</pre>
            </div>
            {Object.keys(selected.last_response || {}).length > 0 && (
              <div className="err-block">
                <div className="err-block-head">
                  {l("Phản hồi cuối", "Last response", "最后响应")}
                  <button type="button" onClick={() => copy(JSON.stringify(selected.last_response, null, 2))}>
                    <Copy size={12} /> {l("Sao chép", "Copy", "复制")}
                  </button>
                </div>
                <pre>{JSON.stringify(selected.last_response, null, 2)}</pre>
              </div>
            )}
            {imageError ? (
              <div className="action-error">{imageError}</div>
            ) : image ? (
              <img src={image} alt={l("Ảnh màn hình lúc xảy ra lỗi", "Screenshot at failure", "错误发生时的截图")} />
            ) : selected.screenshot_available ? (
              <span className="err-note">{l("Đang tải ảnh...", "Loading screenshot...", "正在加载截图...")}</span>
            ) : (
              <span className="err-note">
                {l("Không chụp được ảnh cho lỗi này.", "No screenshot was captured for this error.", "此错误未能截取屏幕。")}
              </span>
            )}
          </div>
        </Modal>
      )}
    </div>
  );
}
