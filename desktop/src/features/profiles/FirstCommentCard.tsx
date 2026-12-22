import { useEffect, useState } from "react";
import { MessageSquarePlus, Plus, Trash2 } from "lucide-react";
import { PlatformLogo, PLATFORM_NAME } from "../../shared/components/PlatformLogo";
import type { ProfileConfig } from "../../shared/types";

/** TikTok is left out: it does not allow links in comments, and a link is mostly what this is for. */
export const FIRST_COMMENT_PLATFORMS = ["youtube", "facebook", "instagram", "x", "threads"] as const;
type FirstCommentPlatform = (typeof FIRST_COMMENT_PLATFORMS)[number];
/** The longest comment each platform takes (as the backend counts it). */
export const FIRST_COMMENT_LIMIT: Record<FirstCommentPlatform, number> = { youtube: 500, facebook: 500, instagram: 300, x: 280, threads: 500 };
const MAX_TEXTS = 30;

type L = (vi: string, en: string, zh: string) => string;

/** Length as the platform counts it: X weighs a link as 23 and most non-Latin characters as 2. */
export function firstCommentLength(text: string, platform: FirstCommentPlatform): number {
  if (platform !== "x") return text.length;
  let total = 0;
  for (const char of text.replace(/https?:\/\/[^\s]+|www\.[^\s]+/gi, "\u0000")) {
    if (char === "\u0000") {
      total += 23;
      continue;
    }
    const code = char.codePointAt(0) ?? 0;
    total += code <= 4351 || (code >= 8192 && code <= 8205) || (code >= 8208 && code <= 8223) || (code >= 8242 && code <= 8247) ? 1 : 2;
  }
  return total;
}

export default function FirstCommentCard({
  profile,
  update,
  l,
}: {
  profile: ProfileConfig;
  update(next: Partial<ProfileConfig>): void;
  l: L;
}) {
  const settings = profile.first_comment;
  const enabled = settings?.enabled === true;
  const chosen = (settings?.platforms ?? [...FIRST_COMMENT_PLATFORMS]) as FirstCommentPlatform[];
  const delay = settings?.delay_minutes ?? 2;
  // Typed text stays here, empty boxes included; the profile keeps only the filled ones.
  const [texts, setTexts] = useState<string[]>(() => (settings?.texts?.length ? settings.texts : [""]));
  useEffect(() => {
    setTexts(profile.first_comment?.texts?.length ? profile.first_comment.texts : [""]);
  }, [profile.id]);

  function save(patch: Partial<NonNullable<ProfileConfig["first_comment"]>>) {
    update({
      first_comment: {
        enabled,
        platforms: chosen,
        delay_minutes: delay,
        texts: texts.map((text) => text.trim()).filter(Boolean),
        ...patch,
      },
    });
  }
  function setText(index: number, value: string) {
    const next = texts.map((text, at) => (at === index ? value : text));
    setTexts(next);
    save({ texts: next.map((text) => text.trim()).filter(Boolean) });
  }
  function removeText(index: number) {
    const next = texts.filter((_, at) => at !== index);
    setTexts(next.length ? next : [""]);
    save({ texts: next.map((text) => text.trim()).filter(Boolean) });
  }
  function togglePlatform(platform: FirstCommentPlatform) {
    const next = chosen.includes(platform) ? chosen.filter((item) => item !== platform) : [...chosen, platform];
    save({ platforms: FIRST_COMMENT_PLATFORMS.filter((item) => next.includes(item)) });
  }

  const publishing = FIRST_COMMENT_PLATFORMS.filter((platform) => profile[platform]?.enabled === true);
  const filled = texts.filter((text) => text.trim()).length;
  return (
    <section className="rp-card rp-fc-card">
      <div className="rp-card-head">
        <div>
          <h3>
            <MessageSquarePlus size={16} aria-hidden="true" />
            {l("Bình luận đầu tiên", "First comment", "首条评论")}
          </h3>
          <p>
            {l(
              "Đăng xong, Relay tự bình luận dưới bài: link Shopee, link mua hàng, lời kêu gọi theo dõi…",
              "After posting, Relay comments under the post: a shop link, a call to follow…",
              "发布后，Relay 会在帖子下发表评论：购物链接、关注引导等。",
            )}
          </p>
        </div>
        <label className="rp-switch" title={enabled ? l("Đang bật", "On", "已启用") : l("Đang tắt", "Off", "已关闭")}>
          <input
            type="checkbox"
            checked={enabled}
            onChange={(event) => save({ enabled: event.target.checked })}
            aria-label={l("Bật bình luận đầu tiên", "Turn on the first comment", "启用首条评论")}
          />
          <i aria-hidden="true" />
        </label>
      </div>
      {enabled && (
        <div className="rp-body rp-first-comment">
          <div className="rp-field">
            <span>{l("Bình luận trên", "Comment on", "评论平台")}</span>
            <div className="rp-fc-platforms">
              {FIRST_COMMENT_PLATFORMS.map((platform) => {
                const on = chosen.includes(platform);
                const posting = publishing.includes(platform);
                return (
                  <button
                    key={platform}
                    type="button"
                    className={`rp-fc-platform ${on ? "on" : ""}`}
                    aria-pressed={on}
                    onClick={() => togglePlatform(platform)}
                    title={posting ? "" : l("Hồ sơ chưa bật đăng lên nền tảng này", "This profile does not post here yet", "此配置尚未启用该平台发布")}
                  >
                    <PlatformLogo platform={platform} size={14} />
                    {PLATFORM_NAME[platform]}
                    {!posting && <em>{l("chưa bật đăng", "not posting", "未发布")}</em>}
                  </button>
                );
              })}
            </div>
            <small className="rp-hint">
              {l(
                "Không có TikTok vì TikTok không cho gắn link trong bình luận.",
                "TikTok is not offered: it does not allow links in comments.",
                "不含 TikTok：TikTok 评论不允许带链接。",
              )}
            </small>
          </div>

          <div className="rp-field">
            <span>
              {l("Nội dung", "Text", "内容")}
              <em>
                {filled > 1
                  ? l(`${filled} mẫu · mỗi bài chọn ngẫu nhiên một mẫu`, `${filled} versions · one picked at random per post`, `${filled} 条 · 每次随机选一条`)
                  : l("Thêm vài mẫu khác nhau để mỗi bài một câu, đỡ giống bot", "Add a few versions so posts differ", "多写几条，避免每次都一样")}
              </em>
            </span>
            {texts.map((text, index) => {
              const over = chosen.filter((platform) => firstCommentLength(text, platform) > FIRST_COMMENT_LIMIT[platform]);
              // The count shown is the one of the platform with the least room left.
              const tightest = [...chosen].sort(
                (a, b) => FIRST_COMMENT_LIMIT[a] - firstCommentLength(text, a) - (FIRST_COMMENT_LIMIT[b] - firstCommentLength(text, b)),
              )[0];
              return (
                <div key={index} className="rp-fc-text">
                  <textarea
                    rows={3}
                    value={text}
                    maxLength={2000}
                    onChange={(event) => setText(index, event.target.value)}
                    placeholder={l(
                      "Ví dụ: 🛒 Mua sản phẩm trong video tại đây: https://s.shopee.vn/…",
                      "e.g. 🛒 Get the product from the video here: https://…",
                      "例如：🛒 视频同款购买链接：https://…",
                    )}
                    aria-label={l(`Mẫu bình luận ${index + 1}`, `Comment ${index + 1}`, `评论 ${index + 1}`)}
                  />
                  <div className="rp-fc-text-foot">
                    {over.length > 0 ? (
                      <span className="bad">
                        {l("Quá dài cho", "Too long for", "超出长度：")}{" "}
                        {over.map((platform) => `${PLATFORM_NAME[platform]} (${firstCommentLength(text, platform)}/${FIRST_COMMENT_LIMIT[platform]})`).join(", ")}
                      </span>
                    ) : (
                      <span>
                        {tightest ? `${firstCommentLength(text, tightest)}/${FIRST_COMMENT_LIMIT[tightest]}` : text.length}
                      </span>
                    )}
                    {(texts.length > 1 || text) && (
                      <button type="button" className="rp-link" onClick={() => removeText(index)}>
                        <Trash2 size={12} aria-hidden="true" />
                        {l("Xóa", "Remove", "删除")}
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
            {texts.length < MAX_TEXTS && (
              <button type="button" className="secondary-button rp-fc-add" onClick={() => setTexts([...texts, ""])}>
                <Plus size={14} aria-hidden="true" />
                {l("Thêm mẫu", "Add version", "添加一条")}
              </button>
            )}
          </div>

          <label className="rp-field rp-fc-delay">
            <span>{l("Bình luận sau", "Comment after", "发布后多久评论")}</span>
            <div>
              <input
                type="number"
                min={0}
                max={120}
                value={delay}
                onChange={(event) => save({ delay_minutes: Math.max(0, Math.min(120, Number(event.target.value) || 0)) })}
              />
              <em>{l("phút kể từ lúc đăng xong", "minutes after the post goes up", "分钟（发布完成后）")}</em>
            </div>
          </label>

          <p className="rp-note">
            {l(
              "Bình luận vào hàng đợi của tab Bình luận, gửi bằng trình duyệt của hồ sơ, có giãn cách và dừng khi gặp CAPTCHA. Chỉ bình luận khi Relay lấy được link bài vừa đăng.",
              "Comments go through the Comments tab's queue, in the profile's browser, paced and stopped on a CAPTCHA. Only when Relay got the new post's link.",
              "评论进入「评论」页的队列，用配置文件的浏览器发送，有间隔，遇到验证码会停止。仅在获取到新帖子链接时评论。",
            )}
          </p>
          {filled === 0 && (
            <p className="rp-fc-warn">{l("Chưa có nội dung nào: chưa bình luận được.", "No text yet: nothing will be posted.", "还没有内容：不会评论。")}</p>
          )}
          {chosen.length === 0 && (
            <p className="rp-fc-warn">{l("Chưa chọn nền tảng nào.", "No platform chosen.", "未选择平台。")}</p>
          )}
        </div>
      )}
    </section>
  );
}
