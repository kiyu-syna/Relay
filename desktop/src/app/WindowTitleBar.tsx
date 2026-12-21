import { type ReactNode, useEffect, useState } from "react";
import appMark from "../assets/relay-mark.png";

/** The window's own title bar. The workspace tabs and live stats sit in it (``children``), as in an IDE. */
export default function WindowTitleBar({ children }: { children?: ReactNode }) {
  const [maximized, setMaximized] = useState(false);

  useEffect(() => {
    let active = true;
    const refresh = () => {
      void window.dyna?.isWindowMaximized?.().then((value) => {
        if (active) setMaximized(value);
      }).catch(() => undefined);
    };
    refresh();
    window.addEventListener("resize", refresh);
    return () => { active = false; window.removeEventListener("resize", refresh); };
  }, []);

  async function toggleMaximize() {
    await window.dyna?.windowControl("maximize");
    const value = await window.dyna?.isWindowMaximized?.();
    setMaximized((current) => value ?? !current);
  }

  return (
    <div className="window-titlebar">
      <div className="window-title-copy">
        <img src={appMark} alt="" />
        <span>Relay</span>
      </div>
      {children}
      <div className="window-controls" role="group" aria-label="Điều khiển cửa sổ">
        <button type="button" title="Thu nhỏ" aria-label="Thu nhỏ" onClick={() => void window.dyna?.windowControl("minimize")}>
          <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M1 6.5h10" /></svg>
        </button>
        <button type="button" title={maximized ? "Khôi phục" : "Phóng to"} aria-label={maximized ? "Khôi phục" : "Phóng to"} onClick={() => void toggleMaximize()}>
          <svg viewBox="0 0 12 12" aria-hidden="true">
            {maximized ? <path d="M3.5 3.5v-2h7v7h-2m-7-5h7v7h-7z" /> : <path d="M1.5 1.5h9v9h-9z" />}
          </svg>
        </button>
        <button type="button" className="window-close" title="Đóng" aria-label="Đóng" onClick={() => void window.dyna?.windowControl("close")}>
          <svg viewBox="0 0 12 12" aria-hidden="true"><path d="m1.5 1.5 9 9m0-9-9 9" /></svg>
        </button>
      </div>
    </div>
  );
}
