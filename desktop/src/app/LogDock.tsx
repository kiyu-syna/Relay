import { ChevronDown, Maximize2, Minimize2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { TerminalLogs } from "../features/log-viewer/TerminalLogsWindow";
import { useI18n } from "../shared/i18n";

const MIN_HEIGHT = 120;
const DEFAULT_HEIGHT = 260;
const STORAGE_KEY = "dyna-log-dock-height";

function savedHeight(): number {
  try {
    const value = Number(localStorage.getItem(STORAGE_KEY));
    return Number.isFinite(value) && value >= MIN_HEIGHT ? value : DEFAULT_HEIGHT;
  } catch {
    return DEFAULT_HEIGHT;
  }
}

interface LogDockProps {
  open: boolean;
  onClose(): void;
}

/** The logs, docked under every workspace. Drag the top edge to resize; the arrows maximise it. */
export default function LogDock({ open, onClose }: LogDockProps) {
  const { l } = useI18n();
  const [height, setHeight] = useState(savedHeight);
  const [maximised, setMaximised] = useState(false);
  const drag = useRef<{ startY: number; startHeight: number } | null>(null);

  useEffect(() => {
    function move(event: MouseEvent) {
      if (!drag.current) return;
      const next = drag.current.startHeight + (drag.current.startY - event.clientY);
      setHeight(Math.max(MIN_HEIGHT, Math.min(next, window.innerHeight - 140)));
    }
    function release() {
      if (!drag.current) return;
      drag.current = null;
      document.body.style.userSelect = "";
    }
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", release);
    return () => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", release);
    };
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, String(height));
    } catch {
      // The height is a convenience only.
    }
  }, [height]);

  if (!open) return null;
  return (
    <section className={`log-dock ${maximised ? "maximised" : ""}`} style={maximised ? undefined : { height }}>
      <div
        className="log-dock-resize"
        onMouseDown={(event) => {
          drag.current = { startY: event.clientY, startHeight: height };
          document.body.style.userSelect = "none";
        }}
        role="separator"
        aria-orientation="horizontal"
        title={l("Kéo để đổi chiều cao", "Drag to resize", "拖动调整高度")}
      />
      <header>
        <strong>{l("Nhật ký", "Logs", "日志")}</strong>
        <div>
          <button
            onClick={() => setMaximised((value) => !value)}
            title={maximised ? l("Thu nhỏ", "Restore", "还原") : l("Phóng to", "Maximise", "最大化")}
          >
            {maximised ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
          </button>
          {maximised && (
            <button onClick={() => setMaximised(false)} title={l("Thu nhỏ", "Restore", "还原")}>
              <ChevronDown size={14} />
            </button>
          )}
          <button onClick={onClose} title={l("Ẩn nhật ký (Ctrl+J)", "Hide logs (Ctrl+J)", "隐藏日志 (Ctrl+J)")}>
            <X size={14} />
          </button>
        </div>
      </header>
      <div className="log-dock-body">
        <TerminalLogs embedded />
      </div>
    </section>
  );
}
