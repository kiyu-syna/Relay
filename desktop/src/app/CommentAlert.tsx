import { ShieldAlert } from "lucide-react";
import { formatDateTime } from "../shared/api/client";
import { usePolling } from "../shared/hooks/usePolling";
import { useI18n } from "../shared/i18n";
import { PLATFORM_NAME } from "../shared/components/PlatformLogo";
import type { CommentAlerts } from "../features/comments/types";

/** Top bar warning for the comment feature: a CAPTCHA waiting for the person now, or accounts stopped or resting. */
export default function CommentAlert({ onOpen }: { onOpen(): void }) {
  const { l } = useI18n();
  const alerts = usePolling<CommentAlerts>("/api/comments/alerts", 10_000);
  const attention = alerts.data?.attention;
  const stopped = alerts.data?.stopped ?? [];
  if (attention) {
    return (
      <button className="stat critical stat-button topbar-captcha" onClick={onOpen} title={attention.message}>
        <ShieldAlert size={12} />
        {l("Cần giải CAPTCHA", "Solve the CAPTCHA", "请完成验证码")} · {PLATFORM_NAME[attention.platform]} {attention.profile_name}
      </button>
    );
  }
  if (!stopped.length) return null;
  const title = stopped
    .map((item) => `${item.profile_name} · ${PLATFORM_NAME[item.platform]}${item.until ? ` (${l("đến", "until", "至")} ${formatDateTime(item.until)})` : ""}: ${item.message}`)
    .join("\n");
  return (
    <button className="stat warning stat-button" onClick={onOpen} title={title}>
      <ShieldAlert size={12} />
      {l("Bình luận tạm dừng", "Comments paused", "评论已暂停")} <b>{stopped.length}</b>
    </button>
  );
}
