import { Pause, Pencil, Play, Plus, Save, Trash2, Zap } from "lucide-react";
import { useState } from "react";
import { formatDateTime } from "../../shared/api/client";
import { EmptyState, StatusPill } from "../../shared/components/Common";
import { PlatformLogo, PLATFORM_NAME } from "../../shared/components/PlatformLogo";
import { useI18n } from "../../shared/i18n";
import { COMPOSE_LABEL, MODE_LABEL, TARGET_LABEL } from "./commentUtils";
import type { CommentRule, CommentSettings, CommentsOverview } from "./types";

type Props = {
  overview: CommentsOverview;
  profileNames: Record<string, string>;
  busy: string;
  act(key: string, path: string, body?: unknown, done?: string): Promise<unknown>;
  onEdit(rule: CommentRule | null): void;
};

export function CommentRules({ overview, profileNames, busy, act, onEdit }: Props) {
  const { l } = useI18n();
  const pick = (pair: readonly [string, string, string]) => l(pair[0], pair[1], pair[2]);

  return (
    <div className="cm-rules">
      <section className="pc-sec">
        <h4>
          {l("Quy tắc tự động", "Automatic rules", "自动规则")}
          <small>{l("Tìm bình luận hoặc bài mới, soạn nội dung, chờ bạn duyệt rồi gửi giãn cách.", "Find new comments or posts, write a reply, wait for your approval, then send spaced out.", "查找新评论或作品、生成内容、等待审核后分批发送。")}</small>
        </h4>
        <div className="cm-rule-head">
          <button className="primary-button" onClick={() => onEdit(null)}>
            <Plus size={14} />
            {l("Thêm quy tắc", "Add rule", "添加规则")}
          </button>
        </div>
        {overview.rules.length === 0 ? (
          <EmptyState message={l("Chưa có quy tắc nào. Thêm một quy tắc để Relay tự trả lời bình luận.", "No rules yet. Add one so Relay replies to comments for you.", "还没有规则。添加规则以自动回复评论。")} />
        ) : (
          <ul className="cm-rule-list">
            {overview.rules.map((rule) => {
              const state = rule.paused_reason
                ? { text: l("Tạm dừng", "Paused", "已暂停"), tone: "danger" as const }
                : rule.enabled
                  ? { text: l("Đang bật", "On", "已开启"), tone: "success" as const }
                  : { text: l("Đang tắt", "Off", "已关闭"), tone: "neutral" as const };
              return (
                <li key={rule.id} className={`pc-card2 cm-rule ${rule.enabled ? "on" : ""}`}>
                  <div className="cm-rule-top">
                    <PlatformLogo platform={rule.platform} size={16} />
                    <div className="cm-rule-title">
                      <b>{rule.name}</b>
                      <small>
                        {profileNames[rule.profile_id] || `#${rule.profile_id}`} · {PLATFORM_NAME[rule.platform]} · {pick(MODE_LABEL[rule.mode])} · {pick(TARGET_LABEL[rule.target])}
                      </small>
                    </div>
                    <StatusPill text={state.text} tone={state.tone} />
                  </div>
                  <p className="cm-meta">
                    {pick(COMPOSE_LABEL[rule.compose])} · {l("tối đa", "max", "最多")} {rule.max_per_run}/{l("lượt", "run", "次")}, {rule.daily_cap}/{l("ngày", "day", "天")} · {l("mỗi", "every", "每")} {rule.interval_minutes} {l("phút", "min", "分钟")}
                    {rule.require_review ? ` · ${l("cần duyệt", "needs review", "需审核")}` : ` · ${l("gửi không cần duyệt", "sends without review", "无需审核")}`}
                  </p>
                  {(rule.last_result || rule.last_error || rule.paused_reason) && (
                    <p className={`cm-meta ${rule.last_error || rule.paused_reason ? "cm-error strong" : ""}`}>
                      {rule.last_run_at && `${formatDateTime(rule.last_run_at)}: `}
                      {rule.paused_reason || rule.last_error || rule.last_result}
                    </p>
                  )}
                  {rule.enabled && !rule.paused_reason && rule.next_run_at && (
                    <p className="cm-meta">{l("Lượt sau", "Next run", "下次运行")}: {formatDateTime(rule.next_run_at)}</p>
                  )}
                  <div className="cm-actions">
                    <button
                      className="secondary-button"
                      disabled={busy !== ""}
                      onClick={() => void act(`toggle:${rule.id}`, `/api/comments/rules/${rule.id}/enabled`, { enabled: !rule.enabled || Boolean(rule.paused_reason) })}
                    >
                      {rule.enabled && !rule.paused_reason ? <Pause size={14} /> : <Play size={14} />}
                      {rule.enabled && !rule.paused_reason ? l("Tắt", "Turn off", "关闭") : l("Bật", "Turn on", "开启")}
                    </button>
                    <button
                      className="secondary-button"
                      disabled={busy !== ""}
                      title={l("Tìm và soạn ngay một lượt", "Find and write one run now", "立即运行一次")}
                      onClick={() => void act(`run:${rule.id}`, `/api/comments/rules/${rule.id}/run`, {}, l("Đã xếp lượt chạy; kết quả hiện ở hàng chờ.", "Run queued; results appear in the queue.", "已排队运行，结果将显示在队列中。"))}
                    >
                      <Zap size={14} />
                      {l("Chạy ngay", "Run now", "立即运行")}
                    </button>
                    <button className="icon-button" title={l("Sửa", "Edit", "编辑")} onClick={() => onEdit(rule)}>
                      <Pencil size={14} />
                    </button>
                    <button
                      className="icon-button danger"
                      title={l("Xóa quy tắc", "Delete rule", "删除规则")}
                      disabled={busy !== ""}
                      onClick={() => {
                        if (window.confirm(l(`Xóa quy tắc "${rule.name}"? Các bình luận chưa gửi của nó sẽ bị hủy.`, `Delete "${rule.name}"? Its unsent comments are canceled.`, `删除规则“${rule.name}”？未发送的评论将被取消。`)))
                          void act(`delete:${rule.id}`, `/api/comments/rules/${rule.id}/delete`, {});
                      }}
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </section>
      <SafetySettings settings={overview.settings} busy={busy} act={act} />
    </div>
  );
}

function SafetySettings({ settings, busy, act }: { settings: CommentSettings; busy: string; act: Props["act"] }) {
  const { l } = useI18n();
  const [draft, setDraft] = useState(settings);
  const changed = (Object.keys(draft) as (keyof CommentSettings)[]).some((key) => draft[key] !== settings[key]);
  const field = (key: Exclude<keyof CommentSettings, "enabled">, label: string, min: number, max: number) => (
    <label className="pc-field cm-num">
      <span>{label}</span>
      <input type="number" min={min} max={max} value={draft[key]} onChange={(event) => setDraft({ ...draft, [key]: Number(event.target.value) })} />
    </label>
  );
  return (
    <section className="pc-sec">
      <h4>
        {l("Giới hạn an toàn", "Safety limits", "安全限制")}
        <small>{l("Áp dụng cho mọi quy tắc và bình luận tay của mỗi tài khoản.", "Apply to every rule and manual comment, per account.", "适用于每个账号的所有规则和手动评论。")}</small>
      </h4>
      <div className="pc-card2">
        <div className="cm-grid cm-grid-4">
          {field("account_daily_cap", l("Mỗi tài khoản / ngày", "Per account / day", "每账号/天"), 1, 200)}
          {field("account_hourly_cap", l("Mỗi tài khoản / giờ", "Per account / hour", "每账号/小时"), 1, 60)}
          {field("min_gap_seconds", l("Cách nhau ít nhất (giây)", "Minimum gap (seconds)", "最小间隔（秒）"), 30, 3600)}
          <div className="cm-grid cm-grid-2">
            {field("quiet_start", l("Nghỉ từ (giờ)", "Quiet from (hour)", "静默开始（时）"), 0, 23)}
            {field("quiet_end", l("Đến (giờ)", "Until (hour)", "静默结束（时）"), 0, 23)}
          </div>
        </div>
        <div className="cm-actions">
          <button className="primary-button" disabled={busy !== "" || !changed} onClick={() => void act("settings", "/api/comments/settings", draft, l("Đã lưu giới hạn.", "Limits saved.", "已保存。"))}>
            <Save size={14} />
            {l("Lưu giới hạn", "Save limits", "保存限制")}
          </button>
        </div>
      </div>
    </section>
  );
}
