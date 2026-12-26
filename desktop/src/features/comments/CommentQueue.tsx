import { Check, CheckCheck, Clock3, ExternalLink, Hourglass, Pencil, RotateCcw, Send, Trash2, X } from "lucide-react";
import { useMemo, useState } from "react";
import { formatDateTime } from "../../shared/api/client";
import { EmptyState, StatusPill } from "../../shared/components/Common";
import { PlatformLogo } from "../../shared/components/PlatformLogo";
import { useI18n } from "../../shared/i18n";
import { Tag } from "./CommentTags";
import { sourceLabel, statusLabel, statusTone } from "./commentUtils";
import type { CommentTask, CommentsOverview, TaskStatus } from "./types";

type Filter = "review" | "waiting" | "sent" | "attention" | "all";

const FILTERS: Record<Filter, TaskStatus[]> = {
  review: ["draft"],
  waiting: ["pending", "sending"],
  sent: ["done"],
  attention: ["uncertain", "failed"],
  all: ["draft", "pending", "sending", "uncertain", "done", "failed", "canceled"],
};

type Props = {
  overview: CommentsOverview;
  profileNames: Record<string, string>;
  busy: string;
  act(key: string, path: string, body?: unknown, done?: string): Promise<unknown>;
};

export function CommentQueue({ overview, profileNames, busy, act }: Props) {
  const { l } = useI18n();
  const [filter, setFilter] = useState<Filter>(overview.counts.draft ? "review" : "all");
  const [editing, setEditing] = useState<{ id: string; text: string } | null>(null);
  const rules = useMemo(() => Object.fromEntries(overview.rules.map((rule) => [rule.id, rule.name])), [overview.rules]);
  const rows = overview.tasks.filter((task) => FILTERS[filter].includes(task.status));
  const count = (key: Filter) => FILTERS[key].reduce((sum, status) => sum + (overview.counts[status] || 0), 0);
  const drafts = overview.tasks.filter((task) => task.status === "draft" && task.content.trim());

  async function saveEdit(task: CommentTask) {
    if (!editing) return;
    const ok = await act(`edit:${task.id}`, `/api/comments/tasks/${task.id}/content`, { content: editing.text }, l("Đã lưu nội dung.", "Saved.", "已保存。"));
    if (ok !== undefined) setEditing(null);
  }

  const filterNames: Record<Filter, string> = {
    review: l("Chờ duyệt", "Review", "待审核"),
    waiting: l("Đang chờ gửi", "Waiting", "等待"),
    sent: l("Đã gửi", "Sent", "已发送"),
    attention: l("Cần xem", "Needs a look", "需查看"),
    all: l("Tất cả", "All", "全部"),
  };

  return (
    <div className="cm-view">
      <div className="cm-subbar">
        <div className="pq-filters cm-status-filters" role="tablist" aria-label={l("Trạng thái bình luận", "Comment status", "评论状态")}>
          {(Object.keys(FILTERS) as Filter[]).map((key) => (
            <button
              key={key}
              role="tab"
              aria-selected={filter === key}
              className={`${filter === key ? "active" : ""} ${key === "attention" && count(key) ? "has-errors" : ""}`}
              onClick={() => setFilter(key)}
            >
              {filterNames[key]}
              <b className="mono">{count(key)}</b>
            </button>
          ))}
        </div>
        <div className="cm-subbar-actions">
          {filter === "review" && drafts.length > 0 && (
            <button
              className="small-button primary"
              disabled={busy !== ""}
              onClick={() => void act("approve-all", "/api/comments/tasks/approve", { ids: drafts.map((task) => task.id) }, l("Đã duyệt, các bình luận sẽ được gửi giãn cách.", "Approved; they will be sent spaced out.", "已批准，将分批发送。"))}
            >
              <CheckCheck size={13} />
              {l(`Duyệt tất cả (${drafts.length})`, `Approve all (${drafts.length})`, `全部批准（${drafts.length}）`)}
            </button>
          )}
          {(filter === "sent" || filter === "all") && (overview.counts.done || overview.counts.canceled) > 0 && (
            <button className="pc-clear" disabled={busy !== ""} onClick={() => void act("clear", "/api/comments/tasks/clear", {}, l("Đã dọn danh sách.", "Cleared.", "已清理。"))}>
              <Trash2 size={13} />
              {l("Dọn đã gửi/đã hủy", "Clear sent/canceled", "清理已发送/已取消")}
            </button>
          )}
        </div>
      </div>

      {rows.length === 0 ? (
        <EmptyState
          message={
            filter === "review"
              ? l("Không có bình luận nào chờ duyệt.", "Nothing to review.", "没有待审核的评论。")
              : l("Chưa có bình luận nào ở đây.", "Nothing here yet.", "这里还没有评论。")
          }
        />
      ) : (
        <ul className="cm-rows">
          {rows.map((task) => {
            const isEditing = editing?.id === task.id;
            const editable = ["draft", "pending", "failed"].includes(task.status);
            const limit = overview.max_length[task.platform] || 300;
            return (
              <li key={task.id} className={`cm-task ${task.status}`}>
                <PlatformLogo platform={task.platform} size={18} />
                <div className="cm-task-body">
                <div className="cm-task-head">
                  <span className="cm-task-where">
                    <b>{profileNames[task.profile_id] || `${l("Hồ sơ", "Profile", "配置")} ${task.profile_id}`}</b>
                    <Tag tone={task.kind === "reply" ? "violet" : "teal"}>
                      {task.kind === "reply" ? l("Trả lời bình luận", "Reply", "回复") : l("Bình luận bài", "Comment", "评论")}
                    </Tag>
                    <Tag
                      tone={task.source.startsWith("ai") ? "blue" : "plain"}
                      title={
                        task.context_count
                          ? l(`AI đã đọc ${task.context_count} bình luận dưới bài trước khi viết`, `The AI read ${task.context_count} comments under the post first`, `AI 先阅读了 ${task.context_count} 条评论`)
                          : undefined
                      }
                    >
                      {sourceLabel(task.source, l, task.voice)}
                    </Tag>
                    {task.rule_id && rules[task.rule_id] && <small>{rules[task.rule_id]}</small>}
                  </span>
                  <StatusPill text={statusLabel(task.status, l)} tone={statusTone(task.status)} />
                </div>

                {task.target_comment ? (
                  <blockquote className="cm-quote">
                    <b>{task.target_comment.author || task.target_comment.author_id}</b>
                    <span>{task.target_comment.text}</span>
                  </blockquote>
                ) : (
                  task.post_text && <p className="cm-post-text">{task.post_text}</p>
                )}

                {isEditing ? (
                  <div className="cm-edit">
                    <textarea
                      value={editing.text}
                      maxLength={2000}
                      rows={3}
                      onChange={(event) => setEditing({ id: task.id, text: event.target.value })}
                      aria-label={l("Nội dung bình luận", "Comment text", "评论内容")}
                    />
                    <div className="cm-edit-foot">
                      <small className={editing.text.length > limit ? "danger-text" : ""}>
                        {editing.text.length}/{limit}
                      </small>
                      <button className="small-button" onClick={() => setEditing(null)}>
                        <X size={14} />
                        {l("Hủy", "Cancel", "取消")}
                      </button>
                      <button className="small-button primary" disabled={busy !== "" || !editing.text.trim()} onClick={() => void saveEdit(task)}>
                        <Check size={14} />
                        {l("Lưu", "Save", "保存")}
                      </button>
                    </div>
                  </div>
                ) : (
                  <p className={`cm-content ${task.content ? "" : "empty"}`}>
                    {task.content || l("Chưa có nội dung — AI không viết được, hãy tự viết.", "No text: the AI could not write it. Write it yourself.", "没有内容：AI 未能生成，请手动填写。")}
                  </p>
                )}

                <div className="cm-task-foot">
                  {task.status === "pending" && task.scheduled_at && (
                    <Tag tone="amber" icon={<Clock3 size={11} aria-hidden="true" />}>
                      {l("Gửi lúc", "Sends at", "发送时间")} <b>{formatDateTime(task.scheduled_at)}</b>
                    </Tag>
                  )}
                  {(task.status === "done" || task.status === "uncertain") && task.done_at && (
                    <Tag tone={task.status === "done" ? "green" : "amber"} icon={<Clock3 size={11} aria-hidden="true" />}>
                      {l("Đã gửi", "Sent", "已发送")} <b>{formatDateTime(task.done_at)}</b>
                    </Tag>
                  )}
                  {(task.error || task.ai_error) && (
                    <span className={`cm-error ${task.status === "failed" || task.status === "uncertain" ? "strong" : ""}`}>
                      {task.status === "pending" && <Hourglass size={11} aria-hidden="true" />}
                      {task.error || task.ai_error}
                    </span>
                  )}
                  <span className="cm-actions">
                    <button className="icon-button" title={l("Mở bài đăng", "Open the post", "打开作品")} onClick={() => void window.dyna?.openExternal(task.result.url || task.post_url)}>
                      <ExternalLink size={14} />
                    </button>
                    {editable && !isEditing && (
                      <button className="icon-button" title={l("Sửa nội dung", "Edit", "编辑")} onClick={() => setEditing({ id: task.id, text: task.content })}>
                        <Pencil size={14} />
                      </button>
                    )}
                    {task.status === "draft" && (
                      <button
                        className="small-button primary"
                        disabled={busy !== "" || !task.content.trim()}
                        onClick={() => void act(`approve:${task.id}`, "/api/comments/tasks/approve", { ids: [task.id] }, l("Đã duyệt.", "Approved.", "已批准。"))}
                      >
                        <Check size={13} />
                        {l("Duyệt", "Approve", "批准")}
                      </button>
                    )}
                    {(task.status === "draft" || task.status === "pending") && (
                      <>
                        <button
                          className="small-button"
                          disabled={busy !== "" || !task.content.trim()}
                          title={l("Gửi trước mọi bình luận khác, kể cả trong giờ nghỉ. Giới hạn của tài khoản vẫn giữ.", "Send before everything else, also in the quiet hours. The account's limits still hold.", "优先发送，静默时段也会发送；账号限制仍然有效。")}
                          onClick={() => void act(`now:${task.id}`, `/api/comments/tasks/${task.id}/send-now`, {}, l("Đang gửi.", "Sending.", "正在发送。"))}
                        >
                          <Send size={14} />
                          {l("Gửi ngay", "Send now", "立即发送")}
                        </button>
                        <button className="icon-button" title={l("Hủy bình luận này", "Cancel", "取消")} disabled={busy !== ""} onClick={() => void act(`cancel:${task.id}`, "/api/comments/tasks/cancel", { ids: [task.id] })}>
                          <X size={14} />
                        </button>
                      </>
                    )}
                    {task.status === "uncertain" && (
                      <>
                        <button className="small-button" disabled={busy !== ""} onClick={() => void act(`done:${task.id}`, `/api/comments/tasks/${task.id}/done`, {}, l("Đã đánh dấu là đã lên.", "Marked as posted.", "已标记为已发布。"))}>
                          <Check size={14} />
                          {l("Đã thấy trên bài", "It is on the post", "已在作品中看到")}
                        </button>
                        <button
                          className="small-button"
                          disabled={busy !== ""}
                          onClick={() => {
                            if (window.confirm(l("Bạn đã kiểm tra và bình luận KHÔNG có trên bài? Gửi lại có thể tạo bình luận trùng.", "Did you check that the comment is NOT on the post? Sending again may duplicate it.", "确认评论不在作品上？重新发送可能重复。")))
                              void act(`retry:${task.id}`, `/api/comments/tasks/${task.id}/retry`, { checked: true });
                          }}
                        >
                          <RotateCcw size={14} />
                          {l("Không có, gửi lại", "Not there, resend", "没有，重新发送")}
                        </button>
                      </>
                    )}
                    {(task.status === "failed" || task.status === "canceled") && (
                      <button className="small-button" disabled={busy !== ""} onClick={() => void act(`retry:${task.id}`, `/api/comments/tasks/${task.id}/retry`, { checked: false })}>
                        <RotateCcw size={14} />
                        {l("Gửi lại", "Retry", "重试")}
                      </button>
                    )}
                    {["done", "failed", "canceled", "draft"].includes(task.status) && (
                      <button className="icon-button danger" title={l("Xóa khỏi danh sách", "Remove from the list", "从列表删除")} disabled={busy !== ""} onClick={() => void act(`delete:${task.id}`, "/api/comments/tasks/delete", { ids: [task.id] })}>
                        <Trash2 size={14} />
                      </button>
                    )}
                  </span>
                </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {overview.total_tasks > overview.tasks.length && (
        <p className="cm-more">{l(`Đang hiện ${overview.tasks.length}/${overview.total_tasks} mục gần nhất.`, `Showing ${overview.tasks.length} of ${overview.total_tasks}.`, `显示 ${overview.tasks.length}/${overview.total_tasks}。`)}</p>
      )}
    </div>
  );
}
