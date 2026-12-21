import { AlertCircle, Moon, Play, ShieldAlert } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import { request } from "../../shared/api/client";
import { SkeletonRows } from "../../shared/components/Common";
import { PlatformLogo, PLATFORM_NAME } from "../../shared/components/PlatformLogo";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import type { PublisherProfile } from "../../shared/types";
import { CommentQueue } from "./CommentQueue";
import { CommentRules } from "./CommentRules";
import { errorText } from "./commentUtils";
import { ManualComposer } from "./ManualComposer";
import { NEW_RULE, RuleEditor } from "./RuleEditor";
import type { CommentRule, CommentsOverview } from "./types";
import "../publishing/publishing.css";
import "./comments.css";

type View = "queue" | "rules" | "manual";
type EditorState = { rule: Omit<CommentRule, "id"> & { id?: string } } | null;

/** The Bình luận tab: auto replies, auto comments and hand-written replies, all through one safe queue. */
export default function CommentsPage() {
  const { l } = useI18n();
  const overview = usePolling<CommentsOverview>("/api/comments", 5_000);
  const profiles = usePolling<{ profiles: PublisherProfile[] }>("/api/publisher/profiles", 30_000);
  const [view, setView] = useState<View>("queue");
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [editor, setEditor] = useState<EditorState>(null);
  const profileList = useMemo(() => profiles.data?.profiles || [], [profiles.data]);
  const profileNames = useMemo(() => Object.fromEntries(profileList.map((item) => [item.id, item.name || `#${item.id}`])), [profileList]);
  const refresh = overview.refresh;

  const act = useCallback(
    async (key: string, path: string, body: unknown = {}, done = "") => {
      setBusy(key);
      setError("");
      setMessage("");
      try {
        const result = await request<unknown>(path, { method: "POST", body });
        if (done) setMessage(done);
        await refresh();
        return result ?? {};
      } catch (caught) {
        setError(errorText(caught));
        return undefined;
      } finally {
        setBusy("");
      }
    },
    [refresh],
  );

  function openEditor(rule: CommentRule | null) {
    const firstProfile = profileList[0];
    setEditor({
      rule: rule ?? {
        ...NEW_RULE,
        profile_id: firstProfile?.id || "",
        platform: (Object.entries(firstProfile?.platforms || {}).find(([, on]) => on)?.[0] as CommentRule["platform"]) || "tiktok",
      },
    });
  }

  const data = overview.data;
  const blocked = (data?.accounts || []).filter((account) => account.block);
  const views: [View, string, number][] = [
    ["queue", l("Hàng chờ", "Queue", "队列"), data ? data.counts.draft + data.counts.uncertain + data.counts.failed : 0],
    ["rules", l("Quy tắc tự động", "Automatic rules", "自动规则"), data?.rules.length || 0],
    ["manual", l("Trả lời tay", "Reply by hand", "手动回复"), 0],
  ];

  return (
    <div className="page-stack publish-page cm-page">
      <header className="cm-header">
        <div className="pq-heading">
          <h2 className="pq-title">{l("Bình luận", "Comments", "评论")}</h2>
          {data?.activity && <span className="cm-activity">{data.activity}</span>}
          {data?.quiet_now && (
            <span className="cm-quiet" title={l("Trong giờ nghỉ Relay không gửi bình luận.", "Relay sends nothing during quiet hours.", "静默时段不发送评论。")}>
              <Moon size={13} />
              {l("Giờ nghỉ", "Quiet hours", "静默时段")}
            </span>
          )}
        </div>
        <div className="pq-filters" role="tablist" aria-label={l("Phần", "Section", "部分")}>
          {views.map(([key, label, badge]) => (
            <button key={key} role="tab" aria-selected={view === key} className={view === key ? "active" : ""} onClick={() => setView(key)}>
              {label}
              {badge > 0 && <b className="mono">{badge}</b>}
            </button>
          ))}
        </div>
        {data && (
          <label className="switch-row cm-master" title={l("Tắt để dừng mọi việc gửi và mọi quy tắc.", "Turn off to stop all sending and every rule.", "关闭以停止所有发送和规则。")}>
            <input
              type="checkbox"
              checked={data.settings.enabled}
              disabled={busy !== ""}
              onChange={(event) => void act("master", "/api/comments/settings", { enabled: event.target.checked })}
            />
            <span>{data.settings.enabled ? l("Tự động đang chạy", "Automation on", "自动化已开启") : l("Tự động đang dừng", "Automation off", "自动化已停止")}</span>
          </label>
        )}
      </header>

      {error && (
        <div className="pc-result pc-banner error" role="alert">
          <AlertCircle size={15} />
          {error}
        </div>
      )}
      {message && (
        <div className="pc-result pc-banner" role="status">
          {message}
        </div>
      )}
      {blocked.map((account) => (
        <div key={account.key} className="pc-result pc-banner error cm-block" role="alert">
          <ShieldAlert size={15} />
          <PlatformLogo platform={account.platform} size={13} />
          <span>
            <b>
              {account.profile_name} · {PLATFORM_NAME[account.platform]}:
            </b>{" "}
            {account.block?.message}{" "}
            {l("Đã dừng gửi cho tài khoản này. Hãy mở hồ sơ, tự xử lý, rồi bấm Tiếp tục.", "Sending is stopped for this account. Open the profile, sort it out, then press Resume.", "已停止该账号的发送。请打开配置处理后点击继续。")}
          </span>
          <button
            className="secondary-button"
            disabled={busy !== ""}
            onClick={() => void act(`resume:${account.key}`, "/api/comments/accounts/resume", { profile_id: account.profile_id, platform: account.platform }, l("Đã cho tài khoản chạy tiếp.", "Resumed.", "已继续。"))}
          >
            <Play size={14} />
            {l("Tiếp tục", "Resume", "继续")}
          </button>
        </div>
      ))}

      {!data ? (
        overview.error ? (
          <div className="pc-result pc-banner error" role="alert">
            {overview.error}
          </div>
        ) : (
          <SkeletonRows count={5} />
        )
      ) : view === "queue" ? (
        <CommentQueue overview={data} profileNames={profileNames} busy={busy} act={act} />
      ) : view === "rules" ? (
        <CommentRules overview={data} profileNames={profileNames} busy={busy} act={act} onEdit={openEditor} />
      ) : (
        <ManualComposer
          overview={data}
          profiles={profileList}
          onQueued={(text) => {
            setMessage(text);
            void refresh();
          }}
        />
      )}

      {editor && data && (
        <RuleEditor
          rule={editor.rule}
          profiles={profileList}
          styles={data.styles}
          onClose={() => setEditor(null)}
          onSaved={(rule) => {
            setEditor(null);
            setMessage(
              rule.enabled
                ? l("Đã lưu quy tắc.", "Rule saved.", "规则已保存。")
                : l("Đã lưu quy tắc. Quy tắc đang tắt: bấm Bật khi đã xem trước thấy ổn.", "Rule saved. It is off: turn it on once the preview looks right.", "规则已保存（未开启），预览满意后再开启。"),
            );
            setView("rules");
            void refresh();
          }}
        />
      )}
    </div>
  );
}
