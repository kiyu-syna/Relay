import { Clock3, Pause, Pencil, Play, Plus, Save, Trash2, Zap } from "lucide-react";
import { useState } from "react";
import { formatDateTime } from "../../shared/api/client";
import { StatusPill } from "../../shared/components/Common";
import { PlatformLogo, PLATFORM_NAME } from "../../shared/components/PlatformLogo";
import { useI18n } from "../../shared/i18n";
import { RunResult, Tag } from "./CommentTags";
import { COMPOSE_LABEL, MODE_LABEL, TARGET_LABEL } from "./commentUtils";
import type { CommentLanguage, CommentRule, CommentSettings, CommentsOverview } from "./types";
import { voiceName } from "./voices";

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
    <div className="cm-view">
      <div className="cm-subbar">
        <span className="cm-subbar-text">
          {l(
            "Relay tìm bình luận hoặc bài mới, soạn nội dung, rồi gửi giãn cách — có bước duyệt nếu bạn muốn.",
            "Relay finds new comments or posts, writes the text, and sends it spaced out, after your review if you want.",
            "Relay 查找新评论或作品、生成内容并分批发送，可先审核。",
          )}
        </span>
        <button className="small-button primary" onClick={() => onEdit(null)}>
          <Plus size={13} />
          {l("Thêm quy tắc", "Add rule", "添加规则")}
        </button>
      </div>

      {overview.rules.length === 0 ? (
        <div className="cm-empty">
          <strong>{l("Chưa có quy tắc nào", "No rules yet", "还没有规则")}</strong>
          <span>
            {l(
              "Ví dụ: tự trả lời bình luận mới trên 5 video gần nhất của kênh TikTok, mỗi lượt tối đa 5 câu.",
              "For example: reply to new comments on the channel's 5 latest TikTok videos, up to 5 per run.",
              "例如：自动回复 TikTok 最新 5 个视频的新评论，每次最多 5 条。",
            )}
          </span>
          <button className="small-button primary" onClick={() => onEdit(null)}>
            <Plus size={13} />
            {l("Tạo quy tắc đầu tiên", "Create the first rule", "创建第一条规则")}
          </button>
        </div>
      ) : (
        <ul className="cm-rows">
          {overview.rules.map((rule) => {
            const running = rule.enabled && !rule.paused_reason;
            const state = rule.paused_reason
              ? { text: l("Tạm dừng", "Paused", "已暂停"), tone: "danger" as const }
              : rule.enabled
                ? { text: l("Đang bật", "On", "已开启"), tone: "success" as const }
                : { text: l("Đang tắt", "Off", "已关闭"), tone: "neutral" as const };
            const problem = rule.paused_reason || rule.last_error;
            return (
              <li key={rule.id} className={`cm-rule ${running ? "on" : ""}`}>
                <PlatformLogo platform={rule.platform} size={18} />
                <div className="cm-rule-main">
                  <div className="cm-rule-name">
                    <strong>{rule.name}</strong>
                    <StatusPill text={state.text} tone={state.tone} />
                  </div>
                  <div className="cm-tags">
                    <b className="cm-who">{profileNames[rule.profile_id] || `#${rule.profile_id}`}</b>
                    <Tag>{PLATFORM_NAME[rule.platform]}</Tag>
                    <Tag tone={rule.mode === "auto_reply" ? "violet" : "teal"}>{pick(MODE_LABEL[rule.mode])}</Tag>
                    <Tag>{pick(TARGET_LABEL[rule.target])}</Tag>
                    {rule.compose !== "template" && <VoiceTag ids={rule.ai_styles?.length ? rule.ai_styles : [rule.ai_style]} language={rule.language} />}
                  </div>
                  {problem ? (
                    <small className="cm-error strong">{problem}</small>
                  ) : rule.last_result ? (
                    <div className="cm-tags cm-run">
                      {rule.last_run_at && (
                        <span className="cm-when" title={l("Lượt chạy gần nhất", "Last run", "上次运行")}>
                          <Clock3 size={11} aria-hidden="true" />
                          {formatDateTime(rule.last_run_at)}
                        </span>
                      )}
                      <RunResult text={rule.last_result} />
                    </div>
                  ) : null}
                </div>
                <dl className="cm-rule-facts">
                  <div>
                    <dt>{l("Nội dung", "Text", "内容")}</dt>
                    <dd>{pick(COMPOSE_LABEL[rule.compose])}</dd>
                  </div>
                  <div>
                    <dt>{l("Giới hạn", "Limits", "限制")}</dt>
                    <dd>
                      {rule.max_per_run}/{l("lượt", "run", "次")} · {rule.daily_cap}/{l("ngày", "day", "天")}
                    </dd>
                  </div>
                  <div>
                    <dt>{l("Lượt sau", "Next run", "下次")}</dt>
                    <dd>
                      {running && rule.next_run_at
                        ? formatDateTime(rule.next_run_at)
                        : l(`mỗi ${rule.interval_minutes} phút`, `every ${rule.interval_minutes} min`, `每 ${rule.interval_minutes} 分钟`)}
                    </dd>
                  </div>
                  <div>
                    <dt>{l("Duyệt", "Review", "审核")}</dt>
                    <dd>{rule.require_review ? l("Có", "Yes", "是") : l("Không", "No", "否")}</dd>
                  </div>
                </dl>
                <div className="cm-row-actions">
                  <button
                    className={`small-button ${running ? "" : "primary"}`}
                    disabled={busy !== ""}
                    onClick={() => void act(`toggle:${rule.id}`, `/api/comments/rules/${rule.id}/enabled`, { enabled: !running })}
                  >
                    {running ? <Pause size={13} /> : <Play size={13} />}
                    {running ? l("Tắt", "Turn off", "关闭") : l("Bật", "Turn on", "开启")}
                  </button>
                  <button
                    className="small-button"
                    disabled={busy !== ""}
                    title={l("Tìm và soạn ngay một lượt", "Find and write one run now", "立即运行一次")}
                    onClick={() =>
                      void act(
                        `run:${rule.id}`,
                        `/api/comments/rules/${rule.id}/run`,
                        {},
                        l("Đã xếp lượt chạy; kết quả hiện ở Hàng chờ.", "Run queued; results appear in the queue.", "已排队运行，结果将显示在队列中。"),
                      )
                    }
                  >
                    <Zap size={13} />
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
                      if (
                        window.confirm(
                          l(
                            `Xóa quy tắc "${rule.name}"? Các bình luận chưa gửi của nó sẽ bị hủy.`,
                            `Delete "${rule.name}"? Its unsent comments are canceled.`,
                            `删除规则“${rule.name}”？未发送的评论将被取消。`,
                          ),
                        )
                      )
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

      {/* Keyed on the stored values: the overview is polled, and a new object must not wipe what is being typed. */}
      <SafetySettings key={JSON.stringify(overview.settings)} settings={overview.settings} busy={busy} act={act} />
    </div>
  );
}

/** The rule's voices: the first two by name, the rest counted (all of them in the tooltip). */
function VoiceTag({ ids, language }: { ids: string[]; language?: CommentLanguage }) {
  const { l } = useI18n();
  const names = ids.map((id) => voiceName(id, l));
  const spoken = language === "post" ? l("viết theo ngôn ngữ của bài", "in the post's language", "跟随作品语言") : l("viết tiếng Việt", "in Vietnamese", "用越南语");
  return (
    <Tag tone="blue" title={`${l("Kiểu bình luận", "Comment voice", "评论风格")}: ${names.join(", ")} · ${spoken}`}>
      {names.slice(0, 2).join(", ")}
      {names.length > 2 && ` +${names.length - 2}`}
    </Tag>
  );
}

type NumberKey = Exclude<keyof CommentSettings, "enabled">;

function SafetySettings({ settings, busy, act }: { settings: CommentSettings; busy: string; act: Props["act"] }) {
  const { l } = useI18n();
  const [draft, setDraft] = useState(settings);
  const changed = (Object.keys(draft) as (keyof CommentSettings)[]).some((key) => draft[key] !== settings[key]);
  const box = (key: NumberKey, min: number, max: number, label: string) => (
    <input
      className="cm-inline-num mono"
      type="number"
      min={min}
      max={max}
      value={draft[key]}
      aria-label={label}
      onChange={(event) => setDraft({ ...draft, [key]: Number(event.target.value) })}
    />
  );
  return (
    <section className="cm-safety" aria-label={l("Giới hạn an toàn", "Safety limits", "安全限制")}>
      <div className="cm-safety-head">
        <strong>{l("Giới hạn an toàn", "Safety limits", "安全限制")}</strong>
        <small>{l("Cho mọi quy tắc và bình luận tay, tính riêng từng tài khoản.", "For every rule and manual comment, per account.", "适用于所有规则和手动评论，按账号计算。")}</small>
      </div>
      <div className="cm-safety-line">
        <span>
          {l("Tối đa", "At most", "最多")} {box("account_daily_cap", 1, 200, l("Mỗi ngày", "Per day", "每天"))} {l("bình luận/ngày", "a day", "条/天")}
        </span>
        <span>
          {box("account_hourly_cap", 1, 60, l("Mỗi giờ", "Per hour", "每小时"))} {l("bình luận/giờ", "an hour", "条/小时")}
        </span>
        <span>
          {l("cách nhau ít nhất", "at least", "间隔至少")} {box("min_gap_seconds", 30, 3600, l("Giây giữa hai lần gửi", "Seconds between sends", "两次发送间隔秒数"))} {l("giây", "s apart", "秒")}
        </span>
        <span>
          {l("nghỉ từ", "quiet from", "静默")} {box("quiet_start", 0, 23, l("Giờ bắt đầu nghỉ", "Quiet from", "静默开始"))}
          {l("h đến", ":00 to", "时至")} {box("quiet_end", 0, 23, l("Giờ hết nghỉ", "Quiet until", "静默结束"))}
          {l("h", ":00", "时")}
        </span>
        {changed && (
          <span className="cm-safety-save">
            <button className="small-button" disabled={busy !== ""} onClick={() => setDraft(settings)}>
              {l("Hoàn tác", "Undo", "撤销")}
            </button>
            <button
              className="small-button primary"
              disabled={busy !== ""}
              onClick={() => void act("settings", "/api/comments/settings", draft, l("Đã lưu giới hạn an toàn.", "Limits saved.", "已保存。"))}
            >
              <Save size={13} />
              {l("Lưu", "Save", "保存")}
            </button>
          </span>
        )}
      </div>
    </section>
  );
}
