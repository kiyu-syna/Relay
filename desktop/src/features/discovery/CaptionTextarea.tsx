import { useLayoutEffect, useRef, type CSSProperties, type RefObject, type TextareaHTMLAttributes } from "react";
import "./caption-editor.css";

type Props = TextareaHTMLAttributes<HTMLTextAreaElement> & {
  value: string;
  textareaRef: RefObject<HTMLTextAreaElement | null>;
};

/** Keep native text editing, selection and IME; a synchronized layer supplies hashtag colors. */
export default function CaptionTextarea({ value, textareaRef, onScroll, ...props }: Props) {
  const mirror = useRef<HTMLDivElement>(null);
  const sync = () => {
    const input = textareaRef.current;
    const layer = mirror.current;
    if (!input || !layer) return;
    const styles = getComputedStyle(input);
    for (const key of [
      "fontFamily",
      "fontSize",
      "fontWeight",
      "fontStyle",
      "lineHeight",
      "letterSpacing",
      "paddingTop",
      "paddingRight",
      "paddingBottom",
      "paddingLeft",
      "borderTopWidth",
      "borderRightWidth",
      "borderBottomWidth",
      "borderLeftWidth",
      "textIndent",
      "textAlign",
      "tabSize",
    ] as const) {
      layer.style[key] = styles[key];
    }
    layer.style.width = `${input.clientWidth + parseFloat(styles.borderLeftWidth || "0") + parseFloat(styles.borderRightWidth || "0")}px`;
    layer.scrollTop = input.scrollTop;
    layer.scrollLeft = input.scrollLeft;
  };
  useLayoutEffect(() => {
    sync();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(sync);
    if (textareaRef.current) observer?.observe(textareaRef.current);
    return () => observer?.disconnect();
  }, [value, props.className, props.rows]);

  return (
    <div className="caption-highlight">
      <div
        className="caption-highlight-layer"
        ref={mirror}
        aria-hidden="true"
        style={{ color: "var(--text)" } as CSSProperties}
      >
        {value
          .split(/((?<![\p{L}\p{M}\p{N}_])#[\p{L}\p{M}\p{N}_]+)/gu)
          .map((part, index) => (/^#[\p{L}\p{M}\p{N}_]+$/u.test(part) ? <mark key={index}>{part}</mark> : part))}
        {"\n"}
      </div>
      <textarea
        {...props}
        ref={textareaRef}
        value={value}
        onScroll={(event) => {
          sync();
          onScroll?.(event);
        }}
      />
    </div>
  );
}
