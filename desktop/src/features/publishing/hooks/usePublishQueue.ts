import type { PlatformKey } from "../../../shared/types";
import { useEffect, useMemo, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { request } from "../../../shared/api/client";
import { PLATFORM_NAME } from "../../../shared/components/PlatformLogo";
import { usePolling } from "../../../shared/hooks/usePolling";
import type { Job } from "../../../shared/types";

type Localize = (vi: string, en: string, zh: string) => string;

type PublishQueueOptions = {
  l: Localize;
  setMessage: Dispatch<SetStateAction<string>>;
  setError: Dispatch<SetStateAction<string>>;
};

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

type Deletion = { status: "pending" | "confirmed" } | { status: "failed"; message: string };

function jobKey(job: Job) {
  return `${job.profile_id}:${job.video_id}`;
}

export function usePublishQueue({ l, setMessage, setError }: PublishQueueOptions) {
  const polled = usePolling<{ jobs: Job[]; total: number }>("/api/publisher/jobs?limit=500", 2_000);
  const [busyJob, setBusyJob] = useState("");
  const [deletions, setDeletions] = useState<Record<string, Deletion>>({});
  const deleteRequests = useRef(new Set<string>());
  const deletePending = Object.values(deletions).some(({ status }) => status === "pending");

  const data = useMemo(() => {
    if (!polled.data) return null;
    const visible = polled.data.jobs.filter((job) => {
      const status = deletions[jobKey(job)]?.status;
      return status !== "pending" && status !== "confirmed";
    });
    const hidden = polled.data.jobs.length - visible.length;
    return hidden ? { jobs: visible, total: polled.data.total - hidden } : polled.data;
  }, [polled.data, deletions]);

  useEffect(() => {
    if (!polled.data) return;
    const visibleKeys = new Set(polled.data.jobs.map(jobKey));
    setDeletions((current) => {
      const entries = Object.entries(current);
      const remaining = entries.filter(([key, entry]) => entry.status === "pending" || visibleKeys.has(key));
      return remaining.length === entries.length ? current : Object.fromEntries(remaining);
    });
  }, [polled.data, deletions]);

  async function deleteJob(job: Job) {
    const key = jobKey(job);
    if (deleteRequests.current.has(key) || deletions[key]?.status === "confirmed" || busyJob === "queue-reset") return;
    deleteRequests.current.add(key);
    setDeletions((current) => ({ ...current, [key]: { status: "pending" } }));
    try {
      await request("/api/publisher/jobs/delete", {
        method: "POST",
        body: { profile_id: job.profile_id, video_id: job.video_id },
      });
      setDeletions((current) => ({ ...current, [key]: { status: "confirmed" } }));
      void polled.refresh();
    } catch (error) {
      setDeletions((current) => ({ ...current, [key]: { status: "failed", message: errorText(error) } }));
    } finally {
      deleteRequests.current.delete(key);
    }
  }

  function deleteErrorFor(job: Job) {
    const deletion = deletions[jobKey(job)];
    return deletion?.status === "failed" ? deletion.message : "";
  }

  async function jobAction(action: "retry" | "cancel" | "delete", job: Job) {
    if (action === "delete") return deleteJob(job);
    const key = `${job.profile_id}:${job.video_id}:${action}`;
    setBusyJob(key);
    setError("");
    try {
      await request(`/api/publisher/jobs/${action}`, {
        method: "POST",
        body: { profile_id: job.profile_id, video_id: job.video_id },
      });
      await polled.refresh();
    } catch (error) {
      setError(errorText(error));
    } finally {
      setBusyJob("");
    }
  }

  /** Deletes the post on the platform itself; the queue row then shows how it went. */
  async function removePost(job: Job, platform: PlatformKey) {
    const name = PLATFORM_NAME[platform];
    const failure = job.platforms?.[platform]?.removal_error;
    const question = platform === "youtube" ? l(
      "Xoá vĩnh viễn video này trên YouTube? YouTube không có thùng rác: video, lượt xem và bình luận mất hẳn, không lấy lại được.",
      "Delete this video from YouTube for good? YouTube has no trash: the video, its views and comments cannot be recovered.",
      "永久删除此 YouTube 视频？YouTube 没有回收站：视频、观看次数和评论都无法恢复。",
    ) : l(
      `Xoá bài này trên ${name}? Bài sẽ bị gỡ khỏi tài khoản, người xem không còn thấy nữa.`,
      `Delete this post from ${name}? It is removed from the account and viewers can no longer see it.`,
      `从 ${name} 删除此帖子？帖子将从账号中移除，观众无法再看到。`,
    );
    if (!window.confirm(failure ? `${failure}\n\n${question}` : question)) return;
    setError("");
    try {
      await request("/api/publisher/posts/delete", {
        method: "POST",
        body: { profile_id: job.profile_id, video_id: job.video_id, platform },
      });
      await polled.refresh();
    } catch (error) {
      setError(errorText(error));
    }
  }

  async function resetQueue() {
    if (
      !data?.total ||
      deleteRequests.current.size > 0 ||
      !window.confirm(
        l(
          `Xóa toàn bộ ${data.total} video khỏi hàng đợi? Bài đã đăng vẫn còn trên nền tảng, file video gốc sẽ được giữ nguyên.`,
          `Reset all ${data.total} videos in the Publish Center queue? Original video files will be kept.`,
          `重置发布中心队列中的全部 ${data.total} 个视频？原始视频文件将保留。`,
        ),
      )
    )
      return;
    setBusyJob("queue-reset");
    setError("");
    try {
      const result = await request<{ reset_count: number }>("/api/publisher/jobs/reset", {
        method: "POST",
      });
      await polled.refresh();
      setMessage(
        l(
          `Đã xóa ${result.reset_count} video khỏi hàng đợi.`,
          `Reset ${result.reset_count} videos from the queue.`,
          `已从队列中重置 ${result.reset_count} 个视频。`,
        ),
      );
    } catch (error) {
      setError(errorText(error));
    } finally {
      setBusyJob("");
    }
  }

  return { jobs: { ...polled, data }, busyJob, deletePending, deleteErrorFor, jobAction, resetQueue, removePost };
}
