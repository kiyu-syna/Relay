import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Smile } from "lucide-react";
import { useI18n } from "../../shared/i18n";

const Panel = lazy(() => import("./CaptionEmojiPanel"));

export default function CaptionEmojiButton({ onSelect }: { onSelect(emoji: string): void }) {
  const { l } = useI18n();
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState({ top: 0, left: 0, width: 350, height: 420 });
  const button = useRef<HTMLButtonElement>(null);
  const popup = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!open) return;
    const place = () => {
      const rect = button.current!.getBoundingClientRect();
      const width = Math.min(350, innerWidth - 24);
      const height = Math.min(420, innerHeight - 24);
      setPosition({
        width,
        height,
        left: Math.max(12, Math.min(rect.left, innerWidth - width - 12)),
        top: Math.max(
          12,
          Math.min(
            rect.bottom + height + 8 <= innerHeight ? rect.bottom + 8 : rect.top - height - 8,
            innerHeight - height - 12,
          ),
        ),
      });
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => {
      if (!popup.current?.contains(event.target as Node) && !button.current?.contains(event.target as Node))
        setOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        setOpen(false);
        button.current?.focus();
      }
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape, true);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape, true);
    };
  }, [open]);
  return (
    <>
      <button
        ref={button}
        type="button"
        className="small-button caption-emoji-button"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <Smile size={14} /> Emoji
      </button>
      {open &&
        createPortal(
          <div
            ref={popup}
            role="dialog"
            aria-label={l("Chọn emoji", "Choose emoji", "选择表情")}
            className="caption-emoji-popup"
            style={position}
          >
            <Suspense fallback={<div className="caption-emoji-loading">{l("Đang tải…", "Loading…", "加载中…")}</div>}>
              <Panel
                onSelect={(emoji) => {
                  onSelect(emoji);
                  setOpen(false);
                }}
              />
            </Suspense>
          </div>,
          document.body,
        )}
    </>
  );
}
