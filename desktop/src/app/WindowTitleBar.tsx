import type { ReactNode } from "react";
import appMark from "../assets/relay-mark.png";

/** The window's own title bar. The workspace tabs and live stats sit in it (``children``), as in an IDE. */
export default function WindowTitleBar({ children }: { children?: ReactNode }) {
  return (
    <div className="window-titlebar">
      <div className="window-title-copy">
        <img src={appMark} alt="" />
        <span>Relay</span>
      </div>
      {children}
      <div className="window-controls">
        <button aria-label="Thu nhỏ" onClick={() => void window.dyna?.windowControl("minimize")}>
          −
        </button>
        <button aria-label="Phóng to" onClick={() => void window.dyna?.windowControl("maximize")}>
          □
        </button>
        <button className="window-close" aria-label="Đóng" onClick={() => void window.dyna?.windowControl("close")}>
          ×
        </button>
      </div>
    </div>
  );
}
