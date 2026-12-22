import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { onFilesForPublish } from "../incomingFiles";
import { formatDateTime } from "../../../shared/api/client";
import type { UploadProgress } from "../PublishDropZone";
import { isPhotoPath, isVideoFile, uploadLocalCover, uploadLocalVideo } from "../ingest/uploadLocalFile";
import {
  addToDraft,
  buildRandomSchedule,
  defaultBatchName,
  defaultScheduleDate,
  localDateTimeValue,
  parseScheduleTimes,
  withImages,
  type PublishItemDraft,
} from "../utils";

type Localize = (vi: string, en: string, zh: string) => string;

type PublishDraftOptions = {
  l: Localize;
  setMessage: Dispatch<SetStateAction<string>>;
  setError: Dispatch<SetStateAction<string>>;
};

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function usePublishDraft({ l, setMessage, setError }: PublishDraftOptions) {
  const [items, setItems] = useState<PublishItemDraft[]>([]);
  const [upload, setUpload] = useState<UploadProgress | null>(null);
  const uploading = useRef(false);
  const [batchName, setBatchName] = useState(defaultBatchName);
  const [scheduleStartDate, setScheduleStartDate] = useState(defaultScheduleDate);
  const [videosPerDay, setVideosPerDay] = useState(2);
  // 1 = publish every day, 3 = publish on one day, then skip two days.
  const [dayInterval, setDayInterval] = useState(1);
  const [scheduleTimes, setScheduleTimes] = useState("09:00, 19:00");
  const [scheduleMode, setScheduleMode] = useState<"fixed" | "random">("fixed");
  const [randomStartTime, setRandomStartTime] = useState("09:00");
  const [randomEndTime, setRandomEndTime] = useState("21:00");
  const missingCaptionCount = items.filter((item) => !item.caption.trim()).length;
  const invalidScheduleCount = items.filter((item) => {
    if (!item.scheduled_at) return false;
    const scheduled = new Date(item.scheduled_at).getTime();
    return !Number.isFinite(scheduled) || scheduled <= Date.now() + 30_000;
  }).length;
  const validItems = items.length > 0 && missingCaptionCount === 0 && invalidScheduleCount === 0;

  /** Adds videos by path (picked on this computer, downloaded from a link or received from a phone). */
  function addFilePaths(selected: string[]) {
    if (!items.length && selected.length) setBatchName(defaultBatchName());
    setItems((current) => addToDraft(current, selected));
  }

  // Videos sent over from another page (Discovery's edited videos).
  const addSent = useRef(addFilePaths);
  addSent.current = addFilePaths;
  useEffect(() => onFilesForPublish((paths) => addSent.current(paths)), []);

  async function chooseFiles() {
    setError("");
    setMessage("");
    if (!window.dyna?.selectMedia) {
      setError(
        l(
          "Bộ chọn file chỉ hoạt động trong ứng dụng Relay Desktop.",
          "The file picker is only available in Relay Desktop.",
          "文件选择器仅可在 Relay Desktop 中使用。",
        ),
      );
      return;
    }
    try {
      addFilePaths(await window.dyna.selectMedia());
    } catch (error) {
      setError(errorText(error));
    }
  }

  /** Changes the pictures of a photo post; removing the last one removes the post. */
  function setImages(filePath: string, images: string[]) {
    setItems((current) =>
      current.flatMap((item) => (item.file_path === filePath ? (withImages(item, images) ?? []) : [item])),
    );
  }

  /** More pictures for one photo post, picked with the file window. */
  async function addPhotos(filePath: string) {
    setError("");
    try {
      const picked = ((await window.dyna?.selectMedia?.()) ?? []).filter(isPhotoPath);
      setItems((current) =>
        current.flatMap((item) =>
          item.file_path === filePath ? (withImages(item, [...(item.image_paths ?? []), ...picked]) ?? []) : [item],
        ),
      );
    } catch (error) {
      setError(errorText(error));
    }
  }

  /** Videos dragged onto the list: each is sent to the app one after another, then added by the path it was kept at. */
  async function addDroppedFiles(files: File[]) {
    if (uploading.current) return;
    setError("");
    setMessage("");
    const videos = files.filter((file) => isVideoFile(file) || isPhotoPath(file.name));
    if (!videos.length) {
      setError(
        l(
          "Chỉ nhận video mp4, m4v, mov, webm hoặc ảnh jpg, png.",
          "Only mp4, m4v, mov, webm videos or jpg, png pictures are accepted.",
          "仅支持 mp4、m4v、mov、webm 视频或 jpg、png 图片。",
        ),
      );
      return;
    }
    if (!window.dyna?.localUploadUrl) {
      setError(
        l(
          "Kéo thả chỉ hoạt động trong ứng dụng Relay Desktop. Hãy bấm để chọn file.",
          "Dropping files only works in Relay Desktop. Click to choose files instead.",
          "拖放仅可在 Relay Desktop 中使用，请点击选择文件。",
        ),
      );
      return;
    }
    uploading.current = true;
    const failed: string[] = [];
    const photos: string[] = [];
    try {
      for (const [index, file] of videos.entries()) {
        const progress = { total: videos.length, done: index, name: file.name };
        setUpload({ ...progress, fraction: 0 });
        try {
          // Pictures dropped together make one post, so they are added once all of them arrived.
          if (isPhotoPath(file.name)) photos.push(await uploadLocalCover(file));
          else addFilePaths([await uploadLocalVideo(file, (fraction) => setUpload({ ...progress, fraction }))]);
        } catch (caught) {
          failed.push(`${file.name}: ${errorText(caught)}`);
        }
      }
      if (photos.length) addFilePaths(photos);
    } finally {
      uploading.current = false;
      setUpload(null);
    }
    const skipped = files.length - videos.length;
    if (failed.length || skipped) {
      const parts = [...failed];
      if (skipped) {
        parts.push(
          l(
            `${skipped} file không phải video hay ảnh jpg, png nên được bỏ qua.`,
            `${skipped} files were neither videos nor jpg/png pictures and were skipped.`,
            `${skipped} 个文件不是视频或 jpg/png 图片，已跳过。`,
          ),
        );
      }
      setError(parts.join("\n"));
    }
  }

  function updateItem(filePath: string, changes: Partial<PublishItemDraft>) {
    setItems((current) => current.map((item) => (item.file_path === filePath ? { ...item, ...changes } : item)));
  }

  function applySharedCaption(caption: string) {
    const normalized = caption.trim();
    if (!normalized) {
      setError(l("Hãy nhập mô tả dùng chung.", "Enter a shared caption.", "请输入通用文案。"));
      return false;
    }
    setItems((current) => current.map((item) => ({ ...item, caption: normalized })));
    setError("");
    setMessage(
      l(
        `Đã áp dụng cùng một mô tả cho ${items.length} video.`,
        `Applied the same caption to ${items.length} videos.`,
        `已为 ${items.length} 个视频应用相同文案。`,
      ),
    );
    return true;
  }

  function renewBatchName() {
    setBatchName(defaultBatchName());
  }

  function applyAutoSchedule() {
    setError("");
    setMessage("");
    if (!items.length) {
      setError(
        l(
          "Hãy chọn video trước khi tự chia lịch.",
          "Select videos before generating a schedule.",
          "自动排期前请先选择视频。",
        ),
      );
      return;
    }
    const slots = parseScheduleTimes(scheduleTimes);
    if (!scheduleStartDate) {
      setError(l("Hãy chọn ngày bắt đầu.", "Select a start date.", "请选择开始日期。"));
      return;
    }
    if (scheduleMode === "fixed" && slots.length < videosPerDay) {
      setError(
        l(
          `Cần ít nhất ${videosPerDay} khung giờ hợp lệ cho ${videosPerDay} video/ngày.`,
          `At least ${videosPerDay} valid time slots are required for ${videosPerDay} videos/day.`,
          `每天发布 ${videosPerDay} 个视频至少需要 ${videosPerDay} 个有效时段。`,
        ),
      );
      return;
    }
    const start = new Date(`${scheduleStartDate}T00:00:00`);
    if (!Number.isFinite(start.getTime())) {
      setError(l("Ngày bắt đầu không hợp lệ.", "The start date is invalid.", "开始日期无效。"));
      return;
    }

    if (scheduleMode === "random") {
      const randomValues = buildRandomSchedule(
        items.length,
        scheduleStartDate,
        videosPerDay,
        randomStartTime,
        randomEndTime,
        { dayInterval },
      );
      if (randomValues.length !== items.length) {
        setError(
          l(
            "Không thể tạo đủ giờ ngẫu nhiên trong khoảng đã chọn. Hãy mở rộng khoảng giờ hoặc giảm số video/ngày.",
            "The selected range cannot fit enough random times. Widen the range or reduce videos per day.",
            "所选时间范围无法容纳足够的随机发布时间，请扩大范围或减少每日视频数。",
          ),
        );
        return;
      }
      setItems((current) =>
        current.map((item, index) => ({
          ...item,
          scheduled_at: randomValues[index],
        })),
      );
      setMessage(
        l(
          `Đã tạo giờ đăng ngẫu nhiên cho ${randomValues.length} video trong khoảng ${randomStartTime}–${randomEndTime} mỗi ngày.`,
          `Created random publishing times for ${randomValues.length} videos between ${randomStartTime} and ${randomEndTime} each day.`,
          `已为 ${randomValues.length} 个视频生成每日 ${randomStartTime}–${randomEndTime} 之间的随机发布时间。`,
        ),
      );
      return;
    }

    const generated: string[] = [];
    const minimum = Date.now() + 120_000;
    const maximum = Date.now() + 365 * 24 * 60 * 60 * 1000;
    let dayOffset = 0;
    while (generated.length < items.length && dayOffset <= 365) {
      for (const slot of slots.slice(0, videosPerDay)) {
        const [hour, minute] = slot.split(":").map(Number);
        const candidate = new Date(start);
        candidate.setDate(start.getDate() + dayOffset);
        candidate.setHours(hour, minute, 0, 0);
        const timestamp = candidate.getTime();
        if (timestamp > minimum && timestamp <= maximum) {
          generated.push(localDateTimeValue(candidate));
          if (generated.length === items.length) break;
        }
      }
      dayOffset += dayInterval;
    }
    if (generated.length < items.length) {
      setError(
        l(
          "Không thể xếp đủ lịch trong giới hạn 365 ngày. Hãy chọn ngày gần hơn.",
          "The schedule cannot fit within 365 days. Choose an earlier start date.",
          "无法在 365 天内完成排期，请选择更近的开始日期。",
        ),
      );
      return;
    }
    setItems((current) =>
      current.map((item, index) => ({
        ...item,
        scheduled_at: generated[index],
      })),
    );
    const last = generated[generated.length - 1];
    setMessage(
      l(
        `Đã tự chia lịch cho ${generated.length} video, từ ${formatDateTime(new Date(generated[0]).toISOString())} đến ${formatDateTime(new Date(last).toISOString())}.`,
        `Scheduled ${generated.length} videos from ${formatDateTime(new Date(generated[0]).toISOString())} to ${formatDateTime(new Date(last).toISOString())}.`,
        `已为 ${generated.length} 个视频自动排期。`,
      ),
    );
  }

  function clearAllSchedules() {
    setItems((current) => current.map((item) => ({ ...item, scheduled_at: "" })));
    setMessage(
      l(
        "Đã xóa toàn bộ lịch; các video sẽ chuyển sang đăng ngay.",
        "All schedules were cleared; videos will publish immediately.",
        "所有排期已清除；视频将改为立即发布。",
      ),
    );
    setError("");
  }

  return {
    items,
    setItems,
    batchName,
    setBatchName,
    scheduleStartDate,
    setScheduleStartDate,
    videosPerDay,
    setVideosPerDay,
    dayInterval,
    setDayInterval,
    scheduleTimes,
    setScheduleTimes,
    scheduleMode,
    setScheduleMode,
    randomStartTime,
    setRandomStartTime,
    randomEndTime,
    setRandomEndTime,
    missingCaptionCount,
    invalidScheduleCount,
    validItems,
    chooseFiles,
    addFilePaths,
    addDroppedFiles,
    upload,
    setImages,
    addPhotos,
    updateItem,
    applySharedCaption,
    renewBatchName,
    applyAutoSchedule,
    clearAllSchedules,
  };
}
