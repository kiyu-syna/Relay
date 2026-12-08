import { Cpu, MemoryStick, PanelBottom, Play } from "lucide-react";
import AccountNotice from "../features/account/AccountNotice";
import { usePolling } from "../shared/hooks/usePolling";
import { useI18n } from "../shared/i18n";
import type { BrowserDiagnosticHistory, RuntimeSnapshot } from "../shared/types";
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
  if (value > 90) return "critical";
  if (value >= 75) return "warning";
  return "good";
}

export default function TopBar({ page, logsOpen, onPage, onToggleLogs }: TopBarProps) {
  const { l } = useI18n();
  const workspaces = createWorkspaces(l);
  const runtime = usePolling<RuntimeSnapshot>("/api/runtime", 3000);
  const errorHistory = usePolling<BrowserDiagnosticHistory>("/api/diagnostics/history?limit=1", 10_000);
  const hasErrors = (errorHistory.data?.items?.length ?? 0) > 0;

  const running = runtime.data?.active_profile_ids?.length ?? 0;
  const cpu = Math.round(Number(runtime.data?.resources?.system.cpu_percent || 0));
  const ram = Math.round(Number(runtime.data?.resources?.system.ram_percent || 0));
  return (
    <>
      <nav className="topbar-tabs" role="tablist">
        {workspaces.map(({ key, label, icon: Icon, shortcut }) => (
          <button
            key={key}
            role="tab"
            aria-selected={page === key}
            className={`${page === key ? "active" : ""}${key === "errors" ? (hasErrors ? " has-error" : errorHistory.data ? " no-error" : "") : ""}`}
            onClick={() => onPage(key)}
            title={`${label} (Ctrl+${shortcut})`}
          >
            <Icon size={14} />
            {label}
          </button>
        ))}
      </nav>
      <div className="topbar-stats">
        {/* Both show only when there is something to act on. */}
        {runtime.error && <span className="stat critical">{l("Mất kết nối backend", "Backend unreachable", "后端无法连接")}</span>}
        <AccountNotice onOpen={() => onPage("settings")} />
        <UpdateNotice />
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
