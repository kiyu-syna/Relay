import { Eye, Save } from "lucide-react";
import { useState } from "react";
import { request } from "../../shared/api/client";
import { Modal } from "../../shared/components/Common";
import { PlatformLogo, PLATFORM_NAME } from "../../shared/components/PlatformLogo";
import { useI18n } from "../../shared/i18n";
import type { PlatformKey, PublisherProfile } from "../../shared/types";
import { COMPOSE_LABEL, errorText, lines, MODE_LABEL, sourceLabel, TARGET_LABEL } from "./commentUtils";
import type { CommentRule, CommentTarget, ComposeMode, RulePreview } from "./types";

const PLATFORMS: PlatformKey[] = ["tiktok", "youtube", "facebook", "instagram", "x"];

export const NEW_RULE: Omit<CommentRule, "id" | "profile_id" | "platform"> = {
  name: "",
  mode: "auto_reply",
  target: "own_posts",
  keywords: [],
  post_urls: [],
  compose: "ai_fallback",
  templates: ["{Cảm ơn|Cám ơn} {nick} {nhiều nha|đã ghé kênh nha|đã xem nha} {❤️|🙏|}"],
  ai_style: "creator",
  ai_extra: "",
  allow_links: false,
  match_mode: "all",
  include: [],
  exclude: [],
  scope: "top_only",
  require_review: true,
  enabled: false,
  daily_cap: 20,
  max_per_run: 5,
  interval_minutes: 30,
  recent_posts: 5,
  min_length: 2,
  max_age_hours: 72,
  max_chars: 0,
};

type Draft = Omit<CommentRule, "id"> & { id?: string };
type Props = {
  rule: Draft;
  profiles: PublisherProfile[];
  styles: { id: string; name: string }[];
  onClose(): void;
  onSaved(rule: CommentRule): void;
};

function NumberField({ label, value, min, max, onChange, hint }: { label: string; value: number; min: number; max: number; hint?: string; onChange(value: number): void }) {
  return (
    <label className="pc-field cm-num">
      <span>{label}</span>
      <input type="number" min={min} max={max} value={value} onChange={(event) => onChange(Number(event.target.value))} />
      {hint && <small>{hint}</small>}
    </label>
  );
}

export function RuleEditor({ rule, profiles, styles, onClose, onSaved }: Props) {
  const { l } = useI18n();
  const [draft, setDraft] = useState<Draft>(rule);
  const [templates, setTemplates] = useState(rule.templates.join("\n"));
  const [keywords, setKeywords] = useState(rule.keywords.join("\n"));
  const [urls, setUrls] = useState(rule.post_urls.join("\n"));
  const [include, setInclude] = useState(rule.include.join("\n"));
  const [exclude, setExclude] = useState(rule.exclude.join("\n"));
  const [busy, setBusy] = useState<"" | "save" | "preview">("");
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<RulePreview | null>(null);
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => setDraft((current) => ({ ...current, [key]: value }));
  const profile = profiles.find((item) => item.id === draft.profile_id);
  const targets: CommentTarget[] = draft.mode === "auto_reply" ? ["own_posts", "urls"] : ["keyword", "urls", "own_posts"];

  function payload() {
    return { ...draft, templates: lines(templates), keywords: lines(keywords), post_urls: lines(urls), include: lines(include), exclude: lines(exclude) };
  }

  async function save() {
    setBusy("save");
    setError("");
    try {
      onSaved(await request<CommentRule>("/api/comments/rules", { method: "POST", body: payload() }));
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setBusy("");
    }
  }

  async function runPreview() {
    setBusy("preview");
    setError("");
    setPreview(null);
    try {
      setPreview(await request<RulePreview>("/api/comments/rules/preview", { method: "POST", body: payload(), timeoutMs: 300_000 }));
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setBusy("");
    }
  }

  const pick = (pair: readonly [string, string, string]) => l(pair[0], pair[1], pair[2]);

  return (
    <Modal
      title={draft.id ? l("Sửa quy tắc", "Edit rule", "编辑规则") : l("Quy tắc mới", "New rule", "新规则")}
      onClose={onClose}
      className="cm-editor"
      footer={
        <>
          {error && <p className="danger-text cm-editor-error" role="alert">{error}</p>}
          <button className="secondary-button" disabled={busy !== "" || !draft.profile_id || !draft.platform} onClick={() => void runPreview()}>
            <Eye size={14} />
            {busy === "preview" ? l("Đang mở trình duyệt…", "Opening the browser…", "正在打开浏览器…") : l("Xem trước (không gửi)", "Preview (sends nothing)", "预览（不发送）")}
          </button>
          <button className="primary-button" disabled={busy !== ""} onClick={() => void save()}>
            <Save size={14} />
            {busy === "save" ? l("Đang lưu", "Saving", "保存中") : l("Lưu quy tắc", "Save rule", "保存规则")}
          </button>
        </>
      }
    >
      <div className="cm-form">
        <div className="pc-card2">
          <h4>{l("Tài khoản", "Account", "账号")}</h4>
          <div className="cm-grid">
            <label className="pc-field">
              <span>{l("Hồ sơ", "Profile", "配置")}</span>
              <select value={draft.profile_id} onChange={(event) => set("profile_id", event.target.value)}>
                <option value="">{l("Chọn hồ sơ", "Choose a profile", "选择配置")}</option>
                {profiles.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name || item.id} (#{item.id})
                  </option>
                ))}
              </select>
            </label>
            <div className="pc-field">
              <span>{l("Nền tảng", "Platform", "平台")}</span>
              <div className="pc-chips cm-chips">
                {PLATFORMS.map((platform) => {
                  const enabled = !profile || profile.platforms?.[platform];
                  return (
                    <label key={platform} className={`pc-chip ${draft.platform === platform ? "on" : ""} ${enabled ? "" : "off"}`} title={enabled ? "" : l("Hồ sơ chưa bật nền tảng này", "Not enabled on this profile", "此配置未启用该平台")}>
                      <input type="radio" name="cm-platform" checked={draft.platform === platform} disabled={!enabled} onChange={() => set("platform", platform)} />
                      <PlatformLogo platform={platform} size={12} />
                      {PLATFORM_NAME[platform]}
                    </label>
                  );
                })}
              </div>
            </div>
          </div>
          <label className="pc-field">
            <span>{l("Tên quy tắc", "Rule name", "规则名称")}</span>
            <input value={draft.name} maxLength={80} placeholder={l("Ví dụ: Trả lời fan TikTok", "e.g. Reply to TikTok fans", "例如：回复 TikTok 粉丝")} onChange={(event) => set("name", event.target.value)} />
          </label>
        </div>

        <div className="pc-card2">
          <h4>{l("Làm gì, ở đâu", "What and where", "做什么、在哪里")}</h4>
          <div className="pc-chips cm-chips">
            {(["auto_reply", "auto_comment"] as const).map((mode) => (
              <label key={mode} className={`pc-chip ${draft.mode === mode ? "on" : ""}`}>
                <input
                  type="radio"
                  name="cm-mode"
                  checked={draft.mode === mode}
                  onChange={() => setDraft((current) => ({ ...current, mode, target: mode === "auto_reply" ? "own_posts" : "keyword", scope: mode === "auto_reply" ? "top_only" : "all" }))}
                />
                {pick(MODE_LABEL[mode])}
              </label>
            ))}
          </div>
          <div className="pc-chips cm-chips">
            {targets.map((target) => (
              <label key={target} className={`pc-chip ${draft.target === target ? "on" : ""}`}>
                <input type="radio" name="cm-target" checked={draft.target === target} onChange={() => set("target", target)} />
                {pick(TARGET_LABEL[target])}
              </label>
            ))}
          </div>
          {draft.target === "keyword" && (
            <label className="pc-field">
              <span>{l("Từ khóa tìm bài (mỗi dòng một từ, tối đa 3 được dùng mỗi lượt)", "Search keywords (one per line, up to 3 per run)", "搜索关键词（每行一个，每次最多 3 个）")}</span>
              <textarea rows={3} value={keywords} onChange={(event) => setKeywords(event.target.value)} />
              {draft.platform === "instagram" && <small>{l("Instagram chỉ tìm được theo hashtag.", "Instagram searches hashtags only.", "Instagram 仅支持话题标签。")}</small>}
              {draft.platform === "facebook" && <small className="danger-text">{l("Facebook chưa hỗ trợ tìm theo từ khóa; hãy dùng link bài.", "Facebook keyword search is not supported; use post links.", "Facebook 不支持关键词搜索，请使用链接。")}</small>}
            </label>
          )}
          {draft.target === "urls" && (
            <label className="pc-field">
              <span>{l("Link bài đăng (mỗi dòng một link, đúng nền tảng đã chọn)", "Post links (one per line, on the chosen platform)", "作品链接（每行一个）")}</span>
              <textarea rows={4} value={urls} onChange={(event) => setUrls(event.target.value)} spellCheck={false} />
            </label>
          )}
          <div className="cm-grid cm-grid-4">
            {draft.target === "own_posts" && (
              <NumberField label={l("Số bài mới xét", "Recent posts checked", "检查的最新作品数")} value={draft.recent_posts} min={1} max={20} onChange={(value) => set("recent_posts", value)} />
            )}
            <NumberField label={l("Mỗi lượt tối đa", "Per run, at most", "每次最多")} value={draft.max_per_run} min={1} max={20} onChange={(value) => set("max_per_run", value)} />
            <NumberField label={l("Mỗi ngày tối đa", "Per day, at most", "每天最多")} value={draft.daily_cap} min={1} max={200} onChange={(value) => set("daily_cap", value)} />
            <NumberField label={l("Chạy lại sau (phút)", "Run every (minutes)", "运行间隔（分钟）")} value={draft.interval_minutes} min={10} max={1440} onChange={(value) => set("interval_minutes", value)} />
          </div>
        </div>

        <div className="pc-card2">
          <h4>{l("Lọc", "Filter", "筛选")}</h4>
          {draft.mode === "auto_reply" && (
            <div className="pc-chips cm-chips">
              {(
                [
                  ["top_only", l("Chỉ bình luận gốc", "Top-level comments only", "仅一级评论")],
                  ["all", l("Cả bình luận gốc và phản hồi", "Comments and replies", "评论和回复")],
                  ["reply_only", l("Chỉ phản hồi", "Replies only", "仅回复")],
                ] as const
              ).map(([scope, label]) => (
                <label key={scope} className={`pc-chip ${draft.scope === scope ? "on" : ""}`}>
                  <input type="radio" name="cm-scope" checked={draft.scope === scope} onChange={() => set("scope", scope)} />
                  {label}
                </label>
              ))}
            </div>
          )}
          <div className="cm-grid">
            <label className="pc-field">
              <span>{l("Chỉ khi có từ (mỗi dòng một từ)", "Only when it contains (one per line)", "仅当包含（每行一个）")}</span>
              <textarea rows={3} value={include} onChange={(event) => setInclude(event.target.value)} />
              <select value={draft.match_mode} onChange={(event) => set("match_mode", event.target.value as Draft["match_mode"])}>
                <option value="all">{l("Không lọc theo từ", "No word filter", "不按词筛选")}</option>
                <option value="any">{l("Có một trong các từ", "Any of the words", "包含任一词")}</option>
                <option value="all_terms">{l("Có đủ tất cả các từ", "All of the words", "包含所有词")}</option>
                <option value="regex">{l("Biểu thức chính quy", "Regular expression", "正则表达式")}</option>
              </select>
            </label>
            <label className="pc-field">
              <span>{l("Bỏ qua khi có từ (mỗi dòng một từ)", "Skip when it contains (one per line)", "包含则跳过（每行一个）")}</span>
              <textarea rows={3} value={exclude} onChange={(event) => setExclude(event.target.value)} placeholder={l("ví dụ: lừa đảo\nspam", "e.g. scam\nspam", "例如：骗子\n垃圾")} />
            </label>
          </div>
          <div className="cm-grid cm-grid-4">
            <NumberField label={l("Dài tối thiểu (ký tự)", "Min length (chars)", "最少字数")} value={draft.min_length} min={0} max={200} onChange={(value) => set("min_length", value)} />
            <NumberField label={l("Chỉ trong (giờ, 0 = mọi lúc)", "Only within (hours, 0 = any)", "仅限（小时，0=不限）")} value={draft.max_age_hours} min={0} max={720} onChange={(value) => set("max_age_hours", value)} />
          </div>
        </div>

        <div className="pc-card2">
          <h4>{l("Nội dung", "Text", "内容")}</h4>
          <div className="pc-chips cm-chips">
            {(["ai_fallback", "ai", "template"] as ComposeMode[]).map((compose) => (
              <label key={compose} className={`pc-chip ${draft.compose === compose ? "on" : ""}`}>
                <input type="radio" name="cm-compose" checked={draft.compose === compose} onChange={() => set("compose", compose)} />
                {pick(COMPOSE_LABEL[compose])}
              </label>
            ))}
          </div>
          {draft.compose !== "template" && (
            <div className="cm-grid">
              <label className="pc-field">
                <span>{l("Giọng AI", "AI voice", "AI 风格")}</span>
                <select value={draft.ai_style} onChange={(event) => set("ai_style", event.target.value)}>
                  {styles.map((style) => (
                    <option key={style.id} value={style.id}>
                      {style.name}
                    </option>
                  ))}
                </select>
              </label>
              <NumberField label={l("Dài tối đa (0 = theo giọng)", "Max length (0 = voice default)", "最长（0=默认）")} value={draft.max_chars} min={0} max={500} onChange={(value) => set("max_chars", value)} />
              <label className="pc-field cm-span-2">
                <span>{l("Dặn thêm AI (tùy chọn)", "Extra instructions for the AI (optional)", "给 AI 的额外说明（可选）")}</span>
                <input value={draft.ai_extra} maxLength={400} placeholder={l("Ví dụ: kênh bán đồ handmade, xưng 'shop'", "e.g. a handmade shop, speak as 'the shop'", "例如：手工店铺，自称“小店”")} onChange={(event) => set("ai_extra", event.target.value)} />
              </label>
            </div>
          )}
          <label className="pc-field">
            <span>
              {draft.compose === "ai" ? l("Mẫu câu (không dùng)", "Templates (unused)", "模板（不使用）") : l("Mẫu câu — mỗi dòng một mẫu", "Templates, one per line", "模板，每行一个")}
            </span>
            <textarea rows={4} value={templates} onChange={(event) => setTemplates(event.target.value)} disabled={draft.compose === "ai"} />
            <small>
              {l(
                "{a|b|c}: chọn ngẫu nhiên một. {nick}: tên người bình luận. {author}: tác giả bài. {kw}: từ khóa. Không gửi link trừ khi bật bên dưới.",
                "{a|b|c}: one picked at random. {nick}: commenter. {author}: post author. {kw}: keyword. Links are refused unless allowed below.",
                "{a|b|c}：随机选一。{nick}：评论者。{author}：作者。{kw}：关键词。默认不允许链接。",
              )}
            </small>
          </label>
          <label className="switch-row">
            <input type="checkbox" checked={draft.require_review} onChange={(event) => set("require_review", event.target.checked)} />
            <span>{l("Duyệt từng bình luận trước khi gửi (nên bật)", "Review each comment before it is sent (recommended)", "发送前逐条审核（推荐）")}</span>
          </label>
          <label className="switch-row">
            <input type="checkbox" checked={draft.allow_links} onChange={(event) => set("allow_links", event.target.checked)} />
            <span>{l("Cho phép có link trong bình luận (dễ bị coi là spam)", "Allow links (often treated as spam)", "允许链接（易被判为垃圾）")}</span>
          </label>
        </div>

        {preview && (
          <div className="pc-card2 cm-preview">
            <h4>
              {l("Xem trước", "Preview", "预览")}
              <small>
                {preview.own.handle ? `@${preview.own.handle.replace(/^@/, "")} · ` : ""}
                {preview.summary}
              </small>
            </h4>
            {preview.items.length === 0 ? (
              <p className="cm-meta">{l("Không có gì để bình luận lúc này.", "Nothing to comment on right now.", "目前没有可评论的内容。")}</p>
            ) : (
              <ul className="cm-preview-list">
                {preview.items.map((item, index) => (
                  <li key={`${item.post.url}:${item.comment?.id || index}`}>
                    {item.comment ? (
                      <blockquote className="cm-quote">
                        <b>{item.comment.author}</b>
                        <span>{item.comment.text}</span>
                      </blockquote>
                    ) : (
                      <p className="cm-post-text">{item.post.text || item.post.url}</p>
                    )}
                    <p className={`cm-content ${item.content ? "" : "empty"}`}>{item.content || l("(AI không viết được)", "(AI could not write it)", "（AI 未能生成）")}</p>
                    <small className="cm-meta">
                      {sourceLabel(item.source, l)}
                      {item.ai_error && ` · ${item.ai_error}`}
                    </small>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
    </Modal>
  );
}
