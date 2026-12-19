import { Cpu, KeyRound, MemoryStick, PanelBottom, Play } from "lucide-react";
import { usePolling } from "../shared/hooks/usePolling";
import { useI18n } from "../shared/i18n";
import type { BrowserDiagnosticHistory, PublisherReadiness, RuntimeSnapshot } from "../shared/types";
import { createWorkspaces } from "./navigation";
import type { PageKey } from "./types";
import UpdateNotice from "./UpdateNotice";

interface TopBarProps {
  page: PageKey;
  logsOpen: boolean;
  onPage(page: PageKey): void;
  onToggleLogs(): void;
}

function load(value: number) {
  if (value >= 95) return "critical";
  if (value >= 85) return "warning";
  return "good";
}

/** Settings and error history are system pages: they sit apart from the daily work tabs. */
const SYSTEM_PAGES: PageKey[] = ["settings", "errors"];

export default function TopBar({ page, logsOpen, onPage, onToggleLogs }: TopBarProps) {
  const { l } = useI18n();
  const workspaces = createWorkspaces(l);
  const runtime = usePolling<RuntimeSnapshot>("/api/runtime", 3000);
  const errorHistory = usePolling<BrowserDiagnosticHistory>("/api/diagnostics/history?limit=1", 10_000);
  // Accounts whose publishing session has run out; the backend re-checks them in the background.
  const readiness = usePolling<PublisherReadiness>("/api/publisher/readiness", 60_000);
  const signedOut = (readiness.data?.checks ?? []).filter((check) => check.status === "login_required");
  const hasErrors = (errorHistory.data?.items?.length ?? 0) > 0;

  const running = runtime.data?.active_profile_ids?.length ?? 0;
  const cpu = Math.round(Number(runtime.data?.resources?.system.cpu_percent || 0));
  const ram = Math.round(Number(runtime.data?.resources?.system.ram_percent || 0));
  const renderTab = ({ key, label, icon: Icon, shortcut }: ReturnType<typeof createWorkspaces>[number]) => (
    <button
      key={key}
      role="tab"
      aria-selected={page === key}
      className={`${page === key ? "active" : ""}${key === "errors" && hasErrors ? " has-error" : ""}`}
      onClick={() => onPage(key)}
      title={`${label} (Ctrl+${shortcut})`}
    >
      <Icon size={14} />
      {label}
      {key === "errors" && hasErrors && (
        <i className="tab-dot" role="img" aria-label={l("Có lỗi gần đây", "Recent errors", "有最近的错误")} />
      )}
    </button>
  );
  return (
    <>
      <nav className="topbar-tabs" role="tablist">
        {workspaces.filter((item) => !SYSTEM_PAGES.includes(item.key)).map(renderTab)}
      </nav>
      <div className="topbar-stats">
        {/* Both show only when there is something to act on. */}
        {runtime.error && (
          <span className="stat critical">{l("Mất kết nối backend", "Backend unreachable", "后端无法连接")}</span>
        )}
        {signedOut.length > 0 && (
          <button
            className="stat critical stat-button"
            onClick={() => onPage("profiles")}
            title={signedOut.map((check) => `P${check.profile_id} · ${check.platform}: ${check.message}`).join("\n")}
          >
            <KeyRound size={12} />
            {l("Cần đăng nhập", "Sign-in needed", "需要登录")} <b>{signedOut.length}</b>
          </button>
        )}
        <UpdateNotice />
        <nav className="topbar-tabs topbar-system" role="tablist">
          {workspaces.filter((item) => SYSTEM_PAGES.includes(item.key)).map(renderTab)}
        </nav>
        <span className="topbar-sep" aria-hidden="true" />
        <span className="stat" title={l("Hồ sơ đang chạy", "Running profiles", "运行中的配置文件")}>
          <Play size={12} />
          <b>{running}</b>
          <small>{l("đang chạy", "running", "运行中")}</small>
        </span>
        <span className={`stat ${load(cpu)}`} title={l("CPU của máy", "System CPU", "系统 CPU")}>
          <Cpu size={12} />
          CPU <b>{cpu}%</b>
        </span>
        <span className={`stat ${load(ram)}`} title={l("RAM của máy", "System RAM", "系统内存")}>
          <MemoryStick size={12} />
          RAM <b>{ram}%</b>
        </span>
        <button
          className={`stat-button ${logsOpen ? "on" : ""}`}
          onClick={onToggleLogs}
          title={`${l("Nhật ký", "Logs", "日志")} (Ctrl+J)`}
          aria-pressed={logsOpen}
        >
          <PanelBottom size={12} />
          {l("Nhật ký", "Logs", "日志")}
        </button>
      </div>
    </>
  );
}
