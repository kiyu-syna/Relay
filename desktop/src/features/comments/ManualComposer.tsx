import { CornerDownRight, Download, MessageSquare, Send, Sparkles } from "lucide-react";
import { useState } from "react";
import { request } from "../../shared/api/client";
import { EmptyState } from "../../shared/components/Common";
import { PlatformLogo, PLATFORM_NAME } from "../../shared/components/PlatformLogo";
import { useI18n } from "../../shared/i18n";
import type { PlatformKey, PublisherProfile } from "../../shared/types";
import { errorText } from "./commentUtils";
import type { CommentsOverview, OwnPost, TargetComment } from "./types";

const PLATFORMS: PlatformKey[] = ["tiktok", "youtube", "facebook", "instagram", "x"];
const BROWSER_TIMEOUT = 300_000;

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
  const [busy, setBusy] = useState<"" | "posts" | "read" | "ai" | "queue">("");
  const [error, setError] = useState("");
  const profile = profiles.find((item) => item.id === profileId);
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
      request<{ post_url: string; comments: TargetComment[] }>("/api/comments/read", {
        method: "POST",
        body: { profile_id: profileId, platform, post_url: url.trim() },
        timeoutMs: BROWSER_TIMEOUT,
      }),
    );
    if (result) {
      setComments(result.comments);
      setPostUrl(result.post_url);
    }
  }

  async function suggest() {
    const result = await run("ai", () =>
      request<{ content: string }>("/api/comments/suggest", {
        method: "POST",
        body: { platform, style, post_text: postText, comment_text: replyTo?.text || "", comment_author: replyTo?.author || "" },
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

  return (
    <div className="cm-manual">
      <div className="pc-card2">
        <h4>{l("1. Chọn tài khoản", "1. Choose the account", "1. 选择账号")}</h4>
        <div className="cm-grid">
          <label className="pc-field">
            <span>{l("Hồ sơ", "Profile", "配置")}</span>
            <select
              value={profileId}
              onChange={(event) => {
                setProfileId(event.target.value);
                setPlatform("");
                setPosts(null);
                setComments(null);
              }}
            >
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
              {PLATFORMS.map((item) => {
                const enabled = Boolean(profile?.platforms?.[item]);
                return (
                  <label key={item} className={`pc-chip ${platform === item ? "on" : ""} ${enabled ? "" : "off"}`}>
                    <input type="radio" name="cm-manual-platform" checked={platform === item} disabled={!enabled} onChange={() => choosePlatform(item)} />
                    <PlatformLogo platform={item} size={12} />
                    {PLATFORM_NAME[item]}
                  </label>
                );
              })}
            </div>
          </div>
        </div>
        {block && <p className="danger-text">{block.message}</p>}
      </div>

      {profileId && platform && (
        <div className="pc-card2">
          <h4>{l("2. Chọn bài", "2. Choose the post", "2. 选择作品")}</h4>
          <div className="cm-row">
            <input
              className="cm-grow"
              value={postUrl}
              placeholder={l(`Dán link bài ${PLATFORM_NAME[platform]}…`, `Paste a ${PLATFORM_NAME[platform]} post link…`, `粘贴 ${PLATFORM_NAME[platform]} 链接…`)}
              onChange={(event) => {
                setPostUrl(event.target.value);
                setComments(null);
              }}
              spellCheck={false}
            />
            <button className="secondary-button" disabled={busy !== "" || !postUrl.trim()} onClick={() => void readComments()}>
              <MessageSquare size={14} />
              {busy === "read" ? l("Đang đọc…", "Reading…", "读取中…") : l("Đọc bình luận", "Read comments", "读取评论")}
            </button>
            <button className="secondary-button" disabled={busy !== ""} onClick={() => void loadPosts()}>
              <Download size={14} />
              {busy === "posts" ? l("Đang mở trình duyệt…", "Opening the browser…", "正在打开浏览器…") : l("Tải bài của tôi", "Load my posts", "加载我的作品")}
            </button>
          </div>
          {posts && (
            <>
              {account && <small className="cm-meta">{l("Tài khoản", "Account", "账号")}: {account}</small>}
              {posts.length === 0 ? (
                <EmptyState message={l("Không thấy bài nào.", "No posts found.", "未找到作品。")} />
              ) : (
                <ul className="cm-post-list">
                  {posts.map((post) => (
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
                        <span>{post.text || post.url.replace(/^https:\/\/(www\.)?/, "")}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </div>
      )}

      {comments && (
        <div className="pc-card2">
          <h4>
            {l("3. Bình luận trên bài", "3. Comments on the post", "3. 作品评论")}
            <small> ({comments.length})</small>
          </h4>
          {comments.length === 0 ? (
            <p className="cm-meta">{l("Bài chưa có bình luận. Bạn có thể bình luận vào bài ở bước 4.", "No comments yet. You can comment on the post below.", "暂无评论，可在下方评论作品。")}</p>
          ) : (
            <ul className="cm-comment-list">
              {comments.map((comment) => (
                <li key={comment.id} className={`${replyTo?.id === comment.id ? "active" : ""} ${comment.is_reply ? "reply" : ""}`}>
                  <div>
                    <b>{comment.author || comment.author_id}</b>
                    {comment.mine && <small> · {l("của bạn", "yours", "你的")}</small>}
                    {comment.replied && <small> · {l("đã trả lời", "replied", "已回复")}</small>}
                    <p>{comment.text}</p>
                  </div>
                  <button className="secondary-button" disabled={Boolean(comment.mine) || Boolean(comment.replied)} onClick={() => setReplyTo(replyTo?.id === comment.id ? null : comment)}>
                    <CornerDownRight size={14} />
                    {replyTo?.id === comment.id ? l("Bỏ chọn", "Unselect", "取消") : l("Trả lời", "Reply", "回复")}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {profileId && platform && postUrl.trim() && (
        <div className="pc-card2">
          <h4>
            {replyTo ? l("4. Trả lời bình luận", "4. Reply", "4. 回复评论") : l("4. Bình luận vào bài", "4. Comment on the post", "4. 评论作品")}
            {replyTo && <small> — {replyTo.author}: “{replyTo.text.slice(0, 60)}”</small>}
          </h4>
          <textarea rows={3} value={text} maxLength={2000} onChange={(event) => setText(event.target.value)} aria-label={l("Nội dung", "Text", "内容")} />
          <div className="cm-row">
            <small className={text.length > limit ? "danger-text" : "cm-meta"}>
              {text.length}/{limit}
            </small>
            <span className="cm-grow" />
            <select value={style} onChange={(event) => setStyle(event.target.value)} aria-label={l("Giọng AI", "AI voice", "AI 风格")}>
              {overview.styles.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
            <button className="secondary-button" disabled={busy !== ""} onClick={() => void suggest()}>
              <Sparkles size={14} />
              {busy === "ai" ? l("AI đang viết…", "Writing…", "生成中…") : l("AI gợi ý", "AI suggestion", "AI 建议")}
            </button>
            <button className="primary-button" disabled={busy !== "" || !text.trim() || text.length > limit} onClick={() => void queue()}>
              <Send size={14} />
              {l("Thêm vào hàng chờ gửi", "Queue to send", "加入发送队列")}
            </button>
          </div>
        </div>
      )}
      {error && (
        <p className="danger-text" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
