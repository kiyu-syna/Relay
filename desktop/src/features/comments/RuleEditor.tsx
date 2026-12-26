import { Eye, Save } from "lucide-react";
import { useState } from "react";
import { request } from "../../shared/api/client";
import { Modal } from "../../shared/components/Common";
import { useI18n } from "../../shared/i18n";
import type { PublisherProfile } from "../../shared/types";
import { AccountPicker } from "./AccountPicker";
import { COMPOSE_LABEL, errorText, lines, MODE_LABEL, sourceLabel, TARGET_LABEL } from "./commentUtils";
import type { CommentMode, CommentRule, CommentTarget, ComposeMode, RulePreview } from "./types";
import { VoicePicker } from "./VoicePicker";
import { isBold } from "./voices";

/** The voice a new rule starts with: answering fans on your own posts, blending in on other people's. */
const FIRST_VOICE: Record<CommentMode, string> = { auto_reply: "creator", auto_comment: "crowd" };
/** And the sentence used when the AI fails: thanking a viewer makes no sense under someone else's post. */
const FIRST_TEMPLATE: Record<CommentMode, string> = {
  auto_reply: "{Cảm ơn|Cám ơn} {nick} {nhiều nha|đã ghé kênh nha|đã xem nha} {❤️|🙏|}",
  auto_comment: "{Hay quá|Cuốn thật|Xem mà thích ghê} {👏|🔥|}",
};

export const NEW_RULE: Omit<CommentRule, "id" | "profile_id" | "platform"> = {
  name: "",
  mode: "auto_reply",
  target: "own_posts",
  keywords: [],
  post_urls: [],
  compose: "ai_fallback",
  templates: [FIRST_TEMPLATE.auto_reply],
  ai_style: FIRST_VOICE.auto_reply,
  ai_styles: [FIRST_VOICE.auto_reply],
  language: "post",
  read_context: true,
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
};

/** How far back to look, in hours (0: no limit). */
const AGES = [0, 24, 72, 168, 720];
/** Platforms that tell when a post was made in the lists Relay reads; the others only date their comments. */
const DATED_POSTS = ["tiktok", "x", "threads"];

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
  const voices = draft.ai_styles ?? [draft.ai_style];
  const language = draft.language ?? "vi";
  const noVoice = draft.compose !== "template" && voices.length === 0;
  const readContext = draft.read_context ?? true;
  const replying = draft.mode === "auto_reply";
  // Words typed in the box always count: "all" only means there are none.
  const matchMode = lines(include).length === 0 ? "all" : draft.match_mode === "all" ? "any" : draft.match_mode;
  const targets: CommentTarget[] = draft.mode === "auto_reply" ? ["own_posts", "urls"] : ["keyword", "urls", "own_posts"];

  function chooseMode(mode: CommentMode) {
    if (templates.trim() === FIRST_TEMPLATE[draft.mode]) setTemplates(FIRST_TEMPLATE[mode]);
    setDraft((current) => {
      const untouched = voices.length === 1 && voices[0] === FIRST_VOICE[current.mode];
      return {
        ...current,
        mode,
        target: mode === "auto_reply" ? "own_posts" : "keyword",
        scope: mode === "auto_reply" ? "top_only" : "all",
        ai_styles: untouched ? [FIRST_VOICE[mode]] : voices,
      };
    });
  }

  function payload() {
    return { ...draft, ai_styles: voices, language, read_context: readContext, templates: lines(templates), keywords: lines(keywords), post_urls: lines(urls), match_mode: matchMode, include: lines(include), exclude: lines(exclude) };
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
      setPreview(await request<RulePreview>("/api/comments/rules/preview", { method: "POST", body: payload(), timeoutMs: 600_000 }));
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
          <button className="secondary-button" disabled={busy !== "" || noVoice || !draft.profile_id || !draft.platform} onClick={() => void runPreview()}>
            <Eye size={14} />
            {busy === "preview" ? l("Đang mở trình duyệt…", "Opening the browser…", "正在打开浏览器…") : l("Xem trước (không gửi)", "Preview (sends nothing)", "预览（不发送）")}
          </button>
          <button className="primary-button" disabled={busy !== "" || noVoice} onClick={() => void save()}>
            <Save size={14} />
            {busy === "save" ? l("Đang lưu", "Saving", "保存中") : l("Lưu quy tắc", "Save rule", "保存规则")}
          </button>
        </>
      }
    >
      <div className="cm-form">
        <div className="pc-card2">
          <h4>{l("Tài khoản", "Account", "账号")}</h4>
          <AccountPicker
            profiles={profiles}
            profileId={draft.profile_id}
            platform={draft.platform}
            onChange={(profileId, platform) => setDraft((current) => ({ ...current, profile_id: profileId, platform }))}
          />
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
                  onChange={() => chooseMode(mode)}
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
          <h4>{replying ? l("Trả lời bình luận nào", "Which comments to reply to", "回复哪些评论") : l("Bình luận vào bài nào", "Which posts to comment on", "评论哪些作品")}</h4>
          <p className="cm-voices-intro">
            {replying
              ? l("Relay chỉ trả lời bình luận thỏa hết các điều kiện dưới đây. Không cần lọc thì cứ để nguyên.", "Relay only replies to comments that meet every condition below. Leave them as they are if you do not need a filter.", "Relay 只回复满足以下所有条件的评论。不需要筛选时保持原样即可。")
              : l("Trong các bài tìm được, Relay chỉ bình luận vào bài thỏa hết các điều kiện dưới đây. Không cần lọc thì cứ để nguyên.", "Of the posts it finds, Relay only comments on those that meet every condition below. Leave them as they are if you do not need a filter.", "在找到的作品中，Relay 只评论满足以下所有条件的作品。不需要筛选时保持原样即可。")}
          </p>
          {replying && (
            <div className="cm-choice">
              <span>{l("Loại", "Kind", "类型")}</span>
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
            </div>
          )}
          <div className="cm-choice cm-choice-top">
            <label htmlFor="cm-include">{l("Phải có từ", "Must contain", "必须包含")}</label>
            <div className="cm-words">
              <textarea
                id="cm-include"
                rows={2}
                value={include}
                onChange={(event) => setInclude(event.target.value)}
                placeholder={
                  replying
                    ? l("Để trống: trả lời mọi bình luận\nMỗi dòng một từ, ví dụ: giá bao nhiêu", "Empty: reply to every comment\nOne per line, e.g. how much", "留空：回复所有评论\n每行一个，例如：多少钱")
                    : l("Để trống: lấy mọi bài\nMỗi dòng một từ, ví dụ: công thức", "Empty: take every post\nOne per line, e.g. recipe", "留空：所有作品\n每行一个，例如：食谱")
                }
              />
              {matchMode !== "all" && (
                <div className="pc-chips cm-chips">
                  {(
                    [
                      ["any", l("Có một từ là được", "Any one of them", "包含任一即可")],
                      ["all_terms", l("Phải có đủ các từ", "All of them", "必须全部包含")],
                      ["regex", l("Mỗi dòng là một regex (nâng cao)", "Each line is a regex (advanced)", "每行为正则表达式（高级）")],
                    ] as const
                  ).map(([mode, label]) => (
                    <label key={mode} className={`pc-chip ${matchMode === mode ? "on" : ""}`}>
                      <input type="radio" name="cm-match" checked={matchMode === mode} onChange={() => set("match_mode", mode)} />
                      {label}
                    </label>
                  ))}
                </div>
              )}
            </div>
          </div>
          <div className="cm-choice cm-choice-top">
            <label htmlFor="cm-exclude">{l("Bỏ qua nếu có", "Skip if it has", "包含则跳过")}</label>
            <textarea
              id="cm-exclude"
              rows={2}
              value={exclude}
              onChange={(event) => setExclude(event.target.value)}
              placeholder={l("Để trống: không bỏ qua gì\nMỗi dòng một từ, ví dụ: lừa đảo", "Empty: skip nothing\nOne per line, e.g. scam", "留空：不跳过\n每行一个，例如：骗子")}
            />
          </div>
          {(replying || draft.target !== "urls") && (
            <div className="cm-choice">
              <label htmlFor="cm-age">{replying ? l("Viết trong", "Written in", "发表于") : l("Đăng trong", "Posted in", "发布于")}</label>
              {replying || !draft.platform || DATED_POSTS.includes(draft.platform) ? (
                <select id="cm-age" className="cm-age" value={draft.max_age_hours} onChange={(event) => set("max_age_hours", Number(event.target.value))}>
                  {[...new Set([...AGES, draft.max_age_hours])]
                    .sort((left, right) => (left || Infinity) - (right || Infinity))
                    .map((hours) => (
                      <option key={hours} value={hours}>
                        {hours === 0
                          ? l("Lúc nào cũng được", "Any time", "不限时间")
                          : hours % 24 === 0 && hours > 24
                            ? l(`${hours / 24} ngày qua`, `The last ${hours / 24} days`, `最近 ${hours / 24} 天`)
                            : l(`${hours} giờ qua`, `The last ${hours} hours`, `最近 ${hours} 小时`)}
                      </option>
                    ))}
                </select>
              ) : (
                <p className="cm-voices-intro">{l("Không lọc được: danh sách bài của nền tảng này không ghi ngày đăng.", "Cannot be filtered: this platform's lists do not date the posts.", "无法筛选：该平台的列表不显示发布日期。")}</p>
              )}
            </div>
          )}
          {(replying || draft.compose !== "template") && (
            <div className="cm-choice">
              <label htmlFor="cm-min">{l("Độ dài", "Length", "长度")}</label>
              <div className="cm-min">
                {l("Bỏ qua nếu ngắn hơn", "Skip if shorter than", "短于")}
                <input id="cm-min" type="number" min={0} max={200} value={draft.min_length} onChange={(event) => set("min_length", Number(event.target.value))} />
                {l("ký tự", "characters", "个字符则跳过")}
                <small>
                  {replying
                    ? l("Để khỏi trả lời những câu như “.” (1 ký tự). 0: không xét.", "So a lone “.” (1 character) gets no reply. 0: any length.", "避免回复“.”（1 个字符）之类的评论。0：不限。")
                    : l("AI không xem được hình hay video, nên bài cần có chữ. 0: không xét.", "The AI cannot see pictures or videos, so the post needs words. 0: any length.", "AI 看不到图片或视频，作品需要有文字。0：不限。")}
                </small>
              </div>
            </div>
          )}
        </div>

        <div className="pc-card2">
          <h4>{l("Nội dung", "Text", "内容")}</h4>
          <div className="cm-choice">
            <span>{l("Ai viết", "Who writes", "由谁撰写")}</span>
            <div className="pc-chips cm-chips">
              {(["ai_fallback", "ai", "template"] as ComposeMode[]).map((compose) => (
                <label key={compose} className={`pc-chip ${draft.compose === compose ? "on" : ""}`}>
                  <input type="radio" name="cm-compose" checked={draft.compose === compose} onChange={() => set("compose", compose)} />
                  {pick(COMPOSE_LABEL[compose])}
                </label>
              ))}
            </div>
          </div>
          {draft.compose !== "template" && (
            <>
              <div className="cm-choice">
                <span>{l("Ngôn ngữ", "Language", "语言")}</span>
                <div className="pc-chips cm-chips">
                  {(["post", "vi"] as const).map((value) => (
                    <label key={value} className={`pc-chip ${language === value ? "on" : ""}`}>
                      <input type="radio" name="cm-language" checked={language === value} onChange={() => set("language", value)} />
                      {value === "vi"
                        ? l("Luôn tiếng Việt", "Always Vietnamese", "始终用越南语")
                        : draft.mode === "auto_reply"
                          ? l("Theo người bình luận (họ viết tiếng Anh thì trả lời tiếng Anh)", "The commenter's (English gets an English reply)", "跟随评论者（对方用英语就用英语回复）")
                          : l("Theo bài (bài tiếng Anh thì viết tiếng Anh)", "The post's (English under an English post)", "跟随作品（英语作品就用英语）")}
                    </label>
                  ))}
                </div>
              </div>
              <VoicePicker styles={styles} value={voices} onChange={(value) => set("ai_styles", value)} />
              {voices.some(isBold) && !draft.require_review && (
                <p className="cm-error strong cm-bold-warning">
                  {l(
                    "Các câu này sẽ được gửi thẳng, bạn không xem trước.",
                    "These will be sent without you seeing them first.",
                    "这些评论会直接发送，您不会先看到。",
                  )}
                  <button type="button" className="small-button" onClick={() => set("require_review", true)}>
                    {l("Bật duyệt từng câu", "Review each one", "开启逐条审核")}
                  </button>
                </p>
              )}
              <label className="switch-row">
                <input type="checkbox" checked={readContext} onChange={(event) => set("read_context", event.target.checked)} />
                <span>
                  {draft.mode === "auto_reply"
                    ? l("Cho AI đọc cả các bình luận khác dưới bài để trả lời hợp mạch", "Let the AI read the post's other comments so the reply fits in", "让 AI 阅读该作品的其他评论，使回复更贴合")
                    : l("Cho AI đọc bình luận dưới bài trước khi viết (mở từng bài nên lượt chạy lâu hơn)", "Let the AI read the comments under the post first (opens each post, so a run takes longer)", "让 AI 先阅读作品下的评论（需逐个打开作品，运行时间更长）")}
                </span>
              </label>
              <label className="pc-field">
                <span>{l("Dặn thêm AI (tùy chọn)", "Extra instructions for the AI (optional)", "给 AI 的额外说明（可选）")}</span>
                <input value={draft.ai_extra} maxLength={400} placeholder={l("Ví dụ: kênh bán đồ handmade, xưng 'shop'", "e.g. a handmade shop, speak as 'the shop'", "例如：手工店铺，自称“小店”")} onChange={(event) => set("ai_extra", event.target.value)} />
              </label>
            </>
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
                      {sourceLabel(item.source, l, item.voice)}
                      {item.ai_error && ` · ${item.ai_error}`}
                    </small>
                    {item.thread && item.thread.length > 0 && (
                      <details className="cm-thread">
                        <summary>{l(`AI đã đọc ${item.thread.length} bình luận dưới bài`, `The AI read ${item.thread.length} comments under the post`, `AI 已阅读 ${item.thread.length} 条评论`)}</summary>
                        <ul>
                          {item.thread.map((text) => (
                            <li key={text}>{text}</li>
                          ))}
                        </ul>
                      </details>
                    )}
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
