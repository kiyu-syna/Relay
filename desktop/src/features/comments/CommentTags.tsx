import type { ReactNode } from "react";
import { useI18n } from "../../shared/i18n";

export type TagTone = "blue" | "violet" | "teal" | "green" | "amber" | "red" | "plain";

/** A short coloured label, so the parts of a line are told apart at a glance. */
export function Tag({ tone = "plain", icon, title, children }: { tone?: TagTone; icon?: ReactNode; title?: string; children: ReactNode }) {
  return (
    <span className={`cm-tag ${tone}`} title={title}>
      {icon}
      {children}
    </span>
  );
}

/** One run's result ("tìm thấy 5; tạo 0; bỏ qua: đã làm 3, của chính mình 2") as separate labels. */
export function RunResult({ text }: { text: string }) {
  const { l } = useI18n();
  return (
    <>
      {text
        .split(";")
        .map((part) => part.trim())
        .filter(Boolean)
        .map((part) => {
          const found = part.match(/^tìm thấy (\d+)$/);
          if (found) return <Tag key={part} tone="blue">{l("Tìm thấy", "Found", "找到")} <b>{found[1]}</b></Tag>;
          const made = part.match(/^tạo (\d+)$/);
          if (made) return <Tag key={part} tone={made[1] === "0" ? "plain" : "green"}>{l("Tạo", "Written", "生成")} <b>{made[1]}</b></Tag>;
          const skipped = part.match(/^bỏ qua: (.+)$/);
          if (skipped) {
            const total = (skipped[1].match(/\d+(?=,|$)/g) || []).reduce((sum, count) => sum + Number(count), 0);
            return (
              <span key={part} className="cm-skip">
                <Tag tone="amber">{l("Bỏ qua", "Skipped", "跳过")} <b>{total}</b></Tag>
                <small>{skipped[1]}</small>
              </span>
            );
          }
          return <Tag key={part} tone={part.startsWith("đã đủ") ? "red" : "plain"}>{part.charAt(0).toUpperCase() + part.slice(1)}</Tag>;
        })}
    </>
  );
}
