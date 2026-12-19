import { useEffect, useRef, useState, type ReactNode } from "react";
import { useI18n } from "../../shared/i18n";

const WIDTHS_KEY = "relay.publish.queue.column-widths";
const columns = [
  { id: "index", label: ["#", "#", "#"], width: 42, min: 34, max: 64 },
  { id: "video", label: ["Video", "Video", "视频"], width: 80, min: 72, max: 108 },
  { id: "profile", label: ["Hồ sơ", "Profile", "配置文件"], width: 146, min: 106, max: 240 },
  { id: "caption", label: ["Mô tả", "Caption", "文案"], width: 244, min: 128, max: 640 },
  { id: "plat", label: ["Nền tảng", "Platforms", "平台"], width: 306, min: 194, max: 580 },
  { id: "time", label: ["Thời gian", "Time", "时间"], width: 134, min: 96, max: 230 },
  { id: "act", label: ["Thao tác", "Actions", "操作"], width: 186, min: 112, max: 245 },
] as const;

const sum = (widths: readonly number[]) => widths.reduce((total, width) => total + width, 0);
const defaultWidths = columns.map((column) => column.width);
const minimumWidth = sum(columns.map((column) => column.min));
const maximumWidth = sum(columns.map((column) => column.max));

function savedWidths(): number[] | null {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(WIDTHS_KEY) || "null");
    if (
      Array.isArray(value) &&
      value.every((width) => typeof width === "number" && Number.isFinite(width) && width > 0)
    ) {
      if (value.length === columns.length) return value;
      // The previous layout stored the Status width immediately before Time.
      if (value.length === columns.length + 1) return value.filter((_, index) => index !== 5);
    }
  } catch {
    // The widths can still be adjusted when browser storage is unavailable.
  }
  return null;
}

function fitWidths(preferred: number[], available: number) {
  const minimums = columns.map((column) => column.min * Math.min(1, available / minimumWidth));
  const widths = preferred.map((width, index) => Math.max(minimums[index], Math.min(columns[index].max, width)));
  const change = available - sum(widths);
  const limits = change < 0 ? minimums : columns.map((column) => column.max);
  const room = sum(limits) - sum(widths);
  return { minimums, widths: room ? widths.map((width, index) => width + change * (limits[index] - width) / room) : widths };
}

export function QueueTable({ children }: { children: ReactNode }) {
  const { l } = useI18n();
  const wrap = useRef<HTMLDivElement>(null);
  const drag = useRef<{ start: number; widths: number[] } | null>(null);
  const [widths, setWidths] = useState(savedWidths);
  const [available, setAvailable] = useState(sum(defaultWidths));
  const tableWidth = Math.min(available, maximumWidth);
  const { minimums, widths: fitted } = fitWidths(widths || defaultWidths, tableWidth);

  useEffect(() => {
    const element = wrap.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width > 0) setAvailable(entry.contentRect.width);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!widths) return;
    const timer = window.setTimeout(() => {
      try {
        localStorage.setItem(WIDTHS_KEY, JSON.stringify(widths));
      } catch {
        // Keep using the in-memory widths for this session.
      }
    }, 200);
    return () => window.clearTimeout(timer);
  }, [widths]);

  function resizeLimits(index: number, widths: number[]) {
    const combined = widths[index] + widths[index + 1];
    return {
      min: Math.max(minimums[index], combined - columns[index + 1].max),
      max: Math.min(columns[index].max, combined - minimums[index + 1]),
    };
  }

  function resize(index: number, startWidths: number[], delta: number) {
    const { min, max } = resizeLimits(index, startWidths);
    const width = Math.max(min, Math.min(max, startWidths[index] + delta));
    const next = [...startWidths];
    next[index] = width;
    next[index + 1] -= width - startWidths[index];
    setWidths(next);
  }

  return (
    <div ref={wrap} className="pq-wrap">
      <table
        className="pq-table"
        aria-label={l("Hàng đợi đăng bài", "Publishing queue", "发布队列")}
        style={{ maxWidth: maximumWidth }}
      >
        <colgroup>
          {columns.map((column, index) => (
            <col key={column.id} style={{ width: `${(fitted[index] / tableWidth) * 100}%` }} />
          ))}
        </colgroup>
        <thead>
          <tr>
            {columns.map((column, index) => {
              const [vi, en, zh] = column.label;
              const label = l(vi, en, zh);
              const limits = index < columns.length - 1 ? resizeLimits(index, fitted) : null;
              return (
                <th key={column.id} scope="col" className={`pq-c-${column.id}`}>
                  <span className="pq-column-label">{label}</span>
                  {limits && <span
                    className="pq-column-resize"
                    role="separator"
                    aria-orientation="vertical"
                    aria-label={l(`Đổi độ rộng cột ${label}`, `Resize ${label} column`, `调整${label}列宽`)}
                    aria-valuemin={Math.round(limits.min)}
                    aria-valuemax={Math.round(limits.max)}
                    aria-valuenow={Math.round(fitted[index])}
                    tabIndex={0}
                    onPointerDown={(event) => {
                      if (event.button !== 0 || !event.isPrimary) return;
                      drag.current = { start: event.clientX, widths: fitted };
                      event.currentTarget.setPointerCapture(event.pointerId);
                      event.preventDefault();
                    }}
                    onPointerMove={(event) => {
                      if (drag.current && event.currentTarget.hasPointerCapture(event.pointerId)) {
                        resize(index, drag.current.widths, event.clientX - drag.current.start);
                      }
                    }}
                    onLostPointerCapture={() => { drag.current = null; }}
                    onKeyDown={(event) => {
                      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
                      event.preventDefault();
                      const step = event.shiftKey ? 24 : 8;
                      resize(index, fitted, event.key === "ArrowLeft" ? -step : step);
                    }}
                  />}
                </th>
              );
            })}
          </tr>
        </thead>
        {children}
      </table>
    </div>
  );
}
