import { Ban, RotateCcw, Square, Trash2, type LucideIcon } from "lucide-react";
import { TERMINAL_STATUSES } from "../../shared/components/JobCells";
import { useI18n } from "../../shared/i18n";
import type { Job } from "../../shared/types";

function QueueActionButton({
  slot,
  icon: Icon,
  label,
  onClick,
  disabled,
  title,
  danger,
  accessibleLabel,
}: {
  slot: "schedule" | "secondary" | "primary";
  icon: LucideIcon;
  label: string;
  onClick(): void;
  disabled?: boolean;
  title?: string;
  danger?: boolean;
  accessibleLabel?: string;
}) {
  return (
    <button
      type="button"
      className={`pq-action pq-action-${slot}${danger ? " danger" : ""}`}
      aria-label={accessibleLabel || label}
      title={title || label}
      onClick={onClick}
      disabled={disabled}
    >
      <Icon size={13} aria-hidden="true" />
      <span>{label}</span>
    </button>
  );
}

export function QueueRowActions({
  job,
  busyJob,
  onAction,
}: {
  job: Job;
  busyJob: string;
  onAction(action: "retry" | "cancel" | "delete"): void;
}) {
  const { l } = useI18n();
  const key = `${job.profile_id}:${job.video_id}`;
  const failed = job.status.startsWith("failed");
  const running = job.active && ["uploading", "processing"].includes(job.status);
  const canRetry = failed || job.status === "cancelled";
  const canCancel = !job.active && !failed && !TERMINAL_STATUSES.has(job.status);
  return (
    <div className="pq-action-cell">
      <div className="pq-actions">
        {canRetry && (
          <QueueActionButton
            slot="secondary"
            icon={RotateCcw}
            label={l("Thử lại", "Retry", "重试")}
            disabled={busyJob === `${key}:retry`}
            onClick={() => onAction("retry")}
          />
        )}
        {canCancel && (
          <QueueActionButton
            slot="secondary"
            icon={Ban}
            label={l("Hủy", "Cancel", "取消")}
            disabled={busyJob === `${key}:cancel`}
            onClick={() => onAction("cancel")}
            danger
          />
        )}
        {running ? (
          <QueueActionButton
            slot="primary"
            icon={Square}
            label={l("Dừng", "Stop", "停止")}
            title={l("Ngừng các nền tảng chưa đăng", "Stop posting to remaining platforms", "停止尚未发布的平台")}
            disabled={busyJob === `${key}:cancel`}
            onClick={() => onAction("cancel")}
            danger
          />
        ) : (
          <QueueActionButton
            slot="primary"
            icon={Trash2}
            label={l("Xóa", "Delete", "删除")}
            title={l("Xóa khỏi hàng đợi", "Remove from the queue", "从队列中删除")}
            disabled={busyJob === "queue-reset"}
            onClick={() => onAction("delete")}
            danger
          />
        )}
      </div>
    </div>
  );
}
