import { AlertCircle, CornerDownRight, Download, MessageSquare, Send, Sparkles } from "lucide-react";
import { useState } from "react";
import { request } from "../../shared/api/client";
import { PlatformLogo, PLATFORM_NAME } from "../../shared/components/PlatformLogo";
import { useI18n } from "../../shared/i18n";
import type { PlatformKey, PublisherProfile } from "../../shared/types";
import { AccountPicker } from "./AccountPicker";
import { errorText } from "./commentUtils";
import type { CommentLanguage, CommentsOverview, OwnPost, TargetComment } from "./types";
import { groupVoices, voiceHint, voiceName } from "./voices";

const BROWSER_TIMEOUT = 300_000;
const THREAD_SENT = 40; // the backend keeps the best few of these for the AI

type Props = {
  overview: CommentsOverview;
  profiles: PublisherProfile[];
  onQueued(message: string): void;
};

export function ManualComposer({ overview, profiles, onQueued }: Props) {
  const { l } = useI18n();
  const [profileId, setProfileId] = useState("");
  const [platform, setPlatform] = useState<PlatformKey | "">("");
  const [posts, setPosts] = useState<OwnPost[] | null>(null);
  const [account, setAccount] = useState("");
  const [postUrl, setPostUrl] = useState("");
  const [postText, setPostText] = useState("");
  const [comments, setComments] = useState<TargetComment[] | null>(null);
  const [replyTo, setReplyTo] = useState<TargetComment | null>(null);
  const [text, setText] = useState("");
  const [style, setStyle] = useState("natural");
  const [language, setLanguage] = useState<CommentLanguage>("post");
  const [busy, setBusy] = useState<"" | "posts" | "read" | "ai" | "queue">("");
  const [error, setError] = useState("");
  const limit = platform ? overview.max_length[platform] : 300;
  const block = overview.accounts.find((item) => item.profile_id === profileId && item.platform === platform)?.block;

  async function run<T>(kind: typeof busy, operation: () => Promise<T>): Promise<T | undefined> {
    setBusy(kind);
    setError("");
    try {
      return await operation();
    } catch (caught) {
      setError(errorText(caught));
      return undefined;
    } finally {
      setBusy("");
    }
  }

  function choosePlatform(next: PlatformKey) {
    setPlatform(next);
    setPosts(null);
    setAccount("");
    setComments(null);
    setReplyTo(null);
    setPostUrl("");
    setPostText("");
  }

  async function loadPosts() {
    const result = await run("posts", () =>
      request<{ account: { handle: string; name: string }; posts: OwnPost[] }>("/api/comments/posts", {
        method: "POST",
        body: { profile_id: profileId, platform, limit: 12 },
        timeoutMs: BROWSER_TIMEOUT,
      }),
    );
    if (result) {
      setPosts(result.posts);
      setAccount(result.account.handle || result.account.name);
    }
  }

  async function readComments(url = postUrl) {
    if (!url.trim()) return;
    setReplyTo(null);
    const result = await run("read", () =>
      request<{ post_url: string; post_text?: string; comments: TargetComment[] }>("/api/comments/read", {
        method: "POST",
        body: { profile_id: profileId, platform, post_url: url.trim() },
        timeoutMs: BROWSER_TIMEOUT,
      }),
    );
    if (result) {
      setComments(result.comments);
      setPostUrl(result.post_url);
      if (result.post_text) setPostText(result.post_text);
    }
  }

  async function suggest() {
    // What the others wrote, so the AI fits in; not our own comments, nor the one it is answering.
    const thread = (comments || [])
      .filter((item) => !item.mine && item.id !== replyTo?.id)
      .slice(0, THREAD_SENT)
      .map((item) => item.text.slice(0, 300));
    const result = await run("ai", () =>
      request<{ content: string }>("/api/comments/suggest", {
        method: "POST",
        body: { platform, style, language, post_text: postText, comment_text: replyTo?.text || "", comment_author: replyTo?.author || "", thread },
      }),
    );
    if (result) setText(result.content);
  }

  async function queue() {
    const result = await run("queue", () =>
      request("/api/comments/tasks", {
        method: "POST",
        body: { profile_id: profileId, platform, post_url: postUrl.trim(), post_text: postText, content: text, target_comment: replyTo, send: true },
      }),
    );
    if (result) {
      setText("");
      if (replyTo && comments) setComments(comments.map((item) => (item.id === replyTo.id ? { ...item, replied: true } : item)));
      setReplyTo(null);
      onQueued(l("Đã thêm vào hàng chờ; Relay sẽ gửi khi tới lượt (giữ giãn cách an toàn).", "Queued; Relay sends it when allowed (safety gap applies).", "已加入队列，将在允许时发送。"));
    }
  }

  const ready = Boolean(profileId && platform);

  return (
    <div className="cm-view cm-manual">
      <div className="cm-manual-col">
        <section className="pc-sec">
          <h4>{l("Tài khoản", "Account", "账号")}</h4>
          <div className="pc-card2">
            <AccountPicker
              profiles={profiles}
              profileId={profileId}
              platform={platform}
              onChange={(nextProfile, nextPlatform) => {
                setProfileId(nextProfile);
                choosePlatform(nextPlatform);
              }}
            />
            {block && <p className="cm-error strong">{block.message}</p>}
          </div>
        </section>

        <section className="pc-sec">
          <h4>
            {l("Bài đăng", "Post", "作品")}
            {account && <small>{account}</small>}
          </h4>
          <div className="pc-card2">
            {!ready ? (
              <p className="cm-hint">{l("Chọn tài khoản trước.", "Choose the account first.", "请先选择账号。")}</p>
            ) : (
              <>
                <div className="cm-row">
                  <input
                    className="cm-grow"
                    value={postUrl}
                    placeholder={l(`Dán link bài ${PLATFORM_NAME[platform as PlatformKey]}…`, `Paste a ${PLATFORM_NAME[platform as PlatformKey]} post link…`, `粘贴 ${PLATFORM_NAME[platform as PlatformKey]} 链接…`)}
                    onChange={(event) => {
                      setPostUrl(event.target.value);
                      setPostText("");
                      setComments(null);
                    }}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" && postUrl.trim() && busy === "") void readComments();
                    }}
                    spellCheck={false}
                    aria-label={l("Link bài đăng", "Post link", "作品链接")}
                  />
                  <button className="small-button primary" disabled={busy !== "" || !postUrl.trim()} onClick={() => void readComments()}>
                    <MessageSquare size={13} />
                    {busy === "read" ? l("Đang đọc…", "Reading…", "读取中…") : l("Đọc bình luận", "Read comments", "读取评论")}
                  </button>
                </div>
                <button className="cm-link-button" disabled={busy !== ""} onClick={() => void loadPosts()}>
                  <Download size={13} />
                  {busy === "posts"
                    ? l("Đang mở trình duyệt…", "Opening the browser…", "正在打开浏览器…")
                    : posts
                      ? l("Tải lại bài của tôi", "Reload my posts", "重新加载我的作品")
                      : l("Hoặc chọn từ bài gần đây của tài khoản", "Or pick one of the account's recent posts", "或从账号最近的作品中选择")}
                </button>
                {posts &&
                  (posts.length === 0 ? (
                    <p className="cm-hint">{l("Không thấy bài nào.", "No posts found.", "未找到作品。")}</p>
                  ) : (
                    <ul className="cm-post-list">
                      {posts.map((post, index) => (
                        <li key={post.url}>
                          <button
                            className={postUrl === post.url ? "active" : ""}
                            onClick={() => {
                              setPostUrl(post.url);
                              setPostText(post.text);
                              void readComments(post.url);
                            }}
                            disabled={busy !== ""}
                          >
                            <span className="cm-post-index mono">{index + 1}</span>
                            <span className="cm-post-title">{post.text || post.url.replace(/^https:\/\/(www\.)?/, "")}</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  ))}
              </>
            )}
          </div>
        </section>
      </div>

      <div className="cm-manual-col">
        <section className="pc-sec">
          <h4>
            {l("Bình luận trên bài", "Comments on the post", "作品评论")}
            {comments && <small>{comments.length}</small>}
          </h4>
          <div className="pc-card2 cm-comments-card">
            {!comments ? (
              <p className="cm-hint">
                {busy === "read"
                  ? l("Relay đang mở bài trong hồ sơ để đọc bình luận…", "Relay is opening the post in the profile to read comments…", "Relay 正在配置中打开作品读取评论…")
                  : l("Dán link hoặc chọn một bài để đọc bình luận.", "Paste a link or pick a post to read its comments.", "粘贴链接或选择作品以读取评论。")}
              </p>
            ) : comments.length === 0 ? (
              <p className="cm-hint">{l("Bài chưa có bình luận. Bạn có thể bình luận vào bài ở dưới.", "No comments yet. You can comment on the post below.", "暂无评论，可在下方评论作品。")}</p>
            ) : (
              <ul className="cm-comment-list">
                {comments.map((comment) => {
                  const picked = replyTo?.id === comment.id;
                  const closed = Boolean(comment.mine) || Boolean(comment.replied);
                  return (
                    <li key={comment.id} className={`${picked ? "active" : ""} ${comment.is_reply ? "reply" : ""}`}>
                      <div>
                        <b>{comment.author || comment.author_id}</b>
                        {comment.mine && <small> · {l("của bạn", "yours", "你的")}</small>}
                        {comment.replied && <small> · {l("đã trả lời", "replied", "已回复")}</small>}
                        <p>{comment.text}</p>
                      </div>
                      {!closed && (
                        <button className={`small-button ${picked ? "primary" : ""}`} onClick={() => setReplyTo(picked ? null : comment)}>
                          <CornerDownRight size={13} />
                          {picked ? l("Đang trả lời", "Replying", "回复中") : l("Trả lời", "Reply", "回复")}
                        </button>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </section>

        {ready && postUrl.trim() && (
          <section className="pc-sec">
            <h4>
              {replyTo ? l("Trả lời", "Reply", "回复") : l("Bình luận vào bài", "Comment on the post", "评论作品")}
              {replyTo && (
                <small>
                  {replyTo.author}: “{replyTo.text.slice(0, 60)}”
                </small>
              )}
            </h4>
            <div className="pc-card2">
              <div className="pc-desc">
                <textarea
                  className="pc-caption"
                  rows={3}
                  value={text}
                  maxLength={2000}
                  onChange={(event) => setText(event.target.value)}
                  placeholder={replyTo ? l("Viết câu trả lời…", "Write a reply…", "写回复…") : l("Viết bình luận…", "Write a comment…", "写评论…")}
                  aria-label={l("Nội dung", "Text", "内容")}
                />
                <div className="pc-desc-bar">
                  <select className="cm-style" value={style} onChange={(event) => setStyle(event.target.value)} aria-label={l("Kiểu bình luận", "Comment voice", "评论风格")} title={voiceHint(style, l)}>
                    {groupVoices(overview.styles).map((group) => (
                      <optgroup key={group.id} label={l(group.label[0], group.label[1], group.label[2])}>
                        {group.styles.map((item) => (
                          <option key={item.id} value={item.id}>
                            {voiceName(item.id, l, item.name)}
                          </option>
                        ))}
                      </optgroup>
                    ))}
                  </select>
                  <select className="cm-style" value={language} onChange={(event) => setLanguage(event.target.value as CommentLanguage)} aria-label={l("Ngôn ngữ", "Language", "语言")}>
                    <option value="post">{replyTo ? l("Tiếng của người bình luận", "Commenter's language", "评论者的语言") : l("Tiếng của bài", "Post's language", "作品的语言")}</option>
                    <option value="vi">{l("Tiếng Việt", "Vietnamese", "越南语")}</option>
                  </select>
                  <button type="button" disabled={busy !== ""} onClick={() => void suggest()}>
                    <Sparkles size={13} />
                    {busy === "ai" ? l("AI đang viết…", "Writing…", "生成中…") : l("AI gợi ý", "AI suggestion", "AI 建议")}
                  </button>
                  <span className="pc-spacer" />
                  <span className="pc-counters">
                    <span className={text.length > limit ? "over" : ""}>
                      <PlatformLogo platform={platform as PlatformKey} size={12} />
                      {text.length}/{limit}
                    </span>
                  </span>
                </div>
              </div>
              <div className="pc-actions">
                <button className="primary-button pc-submit" disabled={busy !== "" || !text.trim() || text.length > limit} onClick={() => void queue()}>
                  <Send size={14} />
                  {l("Thêm vào hàng chờ gửi", "Queue to send", "加入发送队列")}
                </button>
                <span className="pc-count">{l("Relay gửi khi tới lượt, giữ giãn cách an toàn.", "Relay sends it when allowed, spaced out.", "Relay 会在允许时分批发送。")}</span>
              </div>
            </div>
          </section>
        )}
        {error && (
          <div className="pc-result error" role="alert">
            <AlertCircle size={13} />
            <span>{error}</span>
          </div>
        )}
      </div>
    </div>
  );
}
