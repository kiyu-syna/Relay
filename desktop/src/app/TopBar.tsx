import { Bell, BellOff, Cpu, MemoryStick, PanelBottom, Play } from "lucide-react";
import { useState } from "react";
import { request } from "../shared/api/client";
import { usePolling } from "../shared/hooks/usePolling";
import { useI18n } from "../shared/i18n";
import type { BrowserDiagnosticHistory, RuntimeSnapshot } from "../shared/types";
import { createWorkspaces } from "./navigation";
import type { PageKey } from "./types";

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
  const telegram = usePolling<{ linked?: boolean; notifications_muted?: boolean }>("/api/telegram/status", 30_000);
  const errorHistory = usePolling<BrowserDiagnosticHistory>("/api/diagnostics/history?limit=1", 10_000);
  const hasErrors = (errorHistory.data?.items?.length ?? 0) > 0;
  const [togglingTelegram, setTogglingTelegram] = useState(false);

  const running = runtime.data?.active_profile_ids?.length ?? 0;
  const cpu = Math.round(Number(runtime.data?.resources?.system.cpu_percent || 0));
  const ram = Math.round(Number(runtime.data?.resources?.system.ram_percent || 0));
  const telegramLinked = telegram.data?.linked === true;
  const telegramMuted = telegram.data?.notifications_muted === true;

  async function toggleTelegram() {
    setTogglingTelegram(true);
    try {
      await request("/api/telegram/mute", { method: "POST", body: { muted: !telegramMuted } });
      await telegram.refresh();
    } catch {
      // The next status poll shows the real state.
    } finally {
      setTogglingTelegram(false);
    }
  }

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
        {telegramLinked && (
          <button
            className={`stat-button ${telegramMuted ? "muted" : "on"}`}
            role="switch"
            aria-checked={!telegramMuted}
            disabled={togglingTelegram}
            onClick={() => void toggleTelegram()}
            title={
              telegramMuted
                ? l("Thông báo Telegram đang tắt - bấm để bật", "Telegram notifications are off - click to turn on", "Telegram 通知已关闭，点击开启")
                : l("Thông báo Telegram đang bật - bấm để tắt", "Telegram notifications are on - click to turn off", "Telegram 通知已开启，点击关闭")
            }
          >
            {telegramMuted ? <BellOff size={12} /> : <Bell size={12} />}
            Telegram
            <i className="topbar-switch" aria-hidden="true" />
          </button>
        )}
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
