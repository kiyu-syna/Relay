import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Clipboard, Film, FolderOpen, Link2, LoaderCircle, RotateCcw, X } from "lucide-react";
import { useI18n } from "../../../shared/i18n";
import {
  cleanErrorMessage,
  type MobileUploadRecord,
  cancelVideoLinkJob,
  getVideoLinkJob,
  ensureThreadsSession,
  inspectVideoLink,
  isThreadsLink,
  startVideoLinkDownload,
  getDefaultDownloadFolder,
  type VideoLinkFile,
  type VideoLinkJob,
} from "./api";
import { findSupportedVideoLinks, formatBytes, formatClock } from "./videoLink";
import {
  canStart,
  chosenName,
  isActive,
  isFinished,
  reduceQueue,
  summarize,
  type QueueItem,
} from "./videoLinkQueue";

interface VideoLinkDialogProps {
  onClose: () => void;
  /** Where finished videos go; without it (the home page) they are only saved to the chosen folder. */
  onImport?: (record: MobileUploadRecord) => Promise<void>;
  initialValue?: string;
}

const PARSE_DELAY_MS = 350;
const POLL_INTERVAL_MS = 700;
const INSPECT_CONCURRENCY = 3;

type SessionResult = { ready: boolean; message: string };
type Translate = (vi: string, en: string, zh: string) => string;

export function VideoLinkDialog({ onClose, onImport, initialValue = "" }: VideoLinkDialogProps) {
  const { l } = useI18n();
  const [items, dispatch] = useReducer(reduceQueue, [] as QueueItem[]);
  const [text, setText] = useState(initialValue);
  const [saveDir, setSaveDir] = useState("");
  const [defaultDir, setDefaultDir] = useState("");
  const [sessionBusy, setSessionBusy] = useState(false);
  const [note, setNote] = useState("");
  const [pump, setPump] = useState(0);
  const itemsRef = useRef<QueueItem[]>(items);
  const saveDirRef = useRef(saveDir);
  const inspecting = useRef(new Set<string>());
  const sessionPromise = useRef<Promise<SessionResult> | null>(null);
  const importChain = useRef<Promise<void>>(Promise.resolve());
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const closing = useRef(false);

  useEffect(() => { itemsRef.current = items; }, [items]);
  useEffect(() => { saveDirRef.current = saveDir; }, [saveDir]);

  const summary = summarize(items);
  const working = summary.active + summary.importing > 0;
  const bridge = window.dyna;
  const canPickFolder = typeof bridge?.selectFolder === "function";

  // Where a download goes when no folder was chosen, shown as the real path.
  useEffect(() => {
    let alive = true;
    void getDefaultDownloadFolder().then((result) => { if (alive && result.folder) setDefaultDir(result.folder); }).catch(() => undefined);
    return () => { alive = false; };
  }, []);

  // Links typed or pasted into the box become rows; the box is then free for more.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      const links = findSupportedVideoLinks(text);
      if (!links.length) return;
      dispatch({ type: "add", urls: links });
      setText("");
    }, PARSE_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [text]);

  const unsupportedText = Boolean(text.trim()) && findSupportedVideoLinks(text).length === 0;

  const ensureSession = useCallback((): Promise<SessionResult> => {
    if (!sessionPromise.current) {
      setSessionBusy(true);
      const failed = (message: string): SessionResult => ({ ready: false, message });
      const attempt = (async (): Promise<SessionResult> => {
        // Dyna Sub mints a Douyin guest session in its own window; Relay has no such window.
        const create = undefined as undefined | (() => Promise<{ ready: boolean; cancelled?: boolean; message?: string }>);
        if (!create) {
          return failed(l("Không tạo được phiên Douyin trong môi trường này.", "A Douyin session cannot be created here.", "当前环境无法创建抖音会话。"));
        }
        const result = await create();
        if (result.ready) return { ready: true, message: "" };
        return failed(result.cancelled
          ? l("Bạn đã đóng cửa sổ xác minh Douyin.", "You closed the Douyin verification window.", "你已关闭抖音验证窗口。")
          : result.message || l("Không tạo được phiên Douyin. Hãy thử lại.", "Could not create a Douyin session. Try again.", "无法创建抖音会话，请重试。"));
      })().catch((reason: unknown) => failed(cleanErrorMessage(reason)));
      sessionPromise.current = attempt.finally(() => {
        sessionPromise.current = null;
        setSessionBusy(false);
      });
    }
    return sessionPromise.current;
  }, [l]);

  // One sign-in at a time, however many Threads links are being checked together.
  const threadsPromise = useRef<Promise<Awaited<ReturnType<typeof ensureThreadsSession>>> | null>(null);
  const threadsSession = useCallback(() => {
    if (!threadsPromise.current) threadsPromise.current = ensureThreadsSession().catch(() => ({ ready: false as const, reason: "failed" as const })).finally(() => { threadsPromise.current = null; });
    return threadsPromise.current;
  }, []);
  const threadsSessionMessage = useCallback((reason: "login" | "failed") => (reason === "login"
    ? l("Threads cần đăng nhập để tải link này. Hãy đăng nhập Threads rồi bấm thử lại.", "Threads needs you to sign in for this link. Sign in to Threads, then try again.", "Threads 需要登录才能下载此链接。请登录 Threads 后重试。")
    : l("Không dùng được phiên Threads. Hãy thử lại.", "The Threads session could not be used. Try again.", "无法使用 Threads 会话，请重试。")), [l]);

  const inspectOne = useCallback(async (item: QueueItem) => {
    const sessionRefused = l("Douyin chưa chấp nhận phiên. Hãy thử lại.", "Douyin did not accept the session. Try again.", "抖音未接受该会话，请重试。");
    try {
      // A Threads link goes with the cookies of the app's signed-in Threads profile (Threads limits visitors who are not signed in).
      if (isThreadsLink(item.url)) {
        const threads = await threadsSession();
        if (!threads.ready) {
          dispatch({ type: "inspectFailed", id: item.id, error: threadsSessionMessage(threads.reason) });
          return;
        }
      }
      let details = await inspectVideoLink(item.url);
      if (details.session_required) {
        const session = await ensureSession();
        if (!session.ready) {
          dispatch({ type: "inspectFailed", id: item.id, error: session.message });
          return;
        }
        details = await inspectVideoLink(item.url);
      }
      if (details.session_required) dispatch({ type: "inspectFailed", id: item.id, error: sessionRefused });
      else if (details.is_live) {
        dispatch({
          type: "inspectFailed", id: item.id,
          error: l("Không thể tải video đang phát trực tiếp.", "Live streams cannot be downloaded.", "无法下载正在直播的视频。"),
        });
      } else dispatch({ type: "inspected", id: item.id, info: details });
    } catch (reason) {
      dispatch({ type: "inspectFailed", id: item.id, error: cleanErrorMessage(reason) });
    }
  }, [ensureSession, l, threadsSession, threadsSessionMessage]);

  // Check a few links at a time, so a long list does not hit one site all at once.
  useEffect(() => {
    for (const item of items) {
      if (item.status !== "inspecting" || inspecting.current.has(item.id)) continue;
      if (inspecting.current.size >= INSPECT_CONCURRENCY) break;
      inspecting.current.add(item.id);
      void inspectOne(item).finally(() => {
        inspecting.current.delete(item.id);
        setPump((count) => count + 1);
      });
    }
  }, [items, pump, inspectOne]);

  const queueImport = useCallback((id: string, file: VideoLinkFile) => {
    importChain.current = importChain.current.then(async () => {
      try {
        if (onImport) await onImport(file);
        dispatch({ type: "imported", id, fileName: file.name, filePath: file.path, hasAudio: file.hasAudio });
      } catch (reason) {
        dispatch({ type: "failed", id, error: cleanErrorMessage(reason) });
      }
    });
  }, [onImport]);

  const startItem = useCallback(async (item: QueueItem) => {
    if (isThreadsLink(item.url)) {
      const threads = await threadsSession();
      if (!threads.ready) {
        dispatch({ type: "failed", id: item.id, error: threadsSessionMessage(threads.reason) });
        return;
      }
    }
    const begin = (): Promise<VideoLinkJob> => startVideoLinkDownload(item.url, saveDirRef.current, chosenName(item));
    try {
      let job = await begin();
      if (job.status === "failed" && job.error_code === "douyin_session" && !item.retried) {
        // The guest identity expired: make a new one and start this link once more.
        dispatch({ type: "sessionRetry", id: item.id });
        const session = await ensureSession();
        if (!session.ready) {
          dispatch({ type: "failed", id: item.id, error: session.message });
          return;
        }
        job = await begin();
      }
      if (job.status === "failed") dispatch({ type: "failed", id: item.id, error: job.error });
      else dispatch({ type: "jobStarted", id: item.id, job });
    } catch (reason) {
      dispatch({ type: "failed", id: item.id, error: cleanErrorMessage(reason) });
    }
  }, [ensureSession, threadsSession, threadsSessionMessage]);

  const startAll = useCallback(async () => {
    const ready = itemsRef.current.filter((item) => item.status === "ready");
    for (const item of ready) dispatch({ type: "starting", id: item.id });
    for (const item of ready) await startItem(item);
  }, [startItem]);

  const onJob = useCallback(async (item: QueueItem, job: VideoLinkJob) => {
    if (job.status === "failed" && job.error_code === "douyin_session" && !item.retried) {
      dispatch({ type: "sessionRetry", id: item.id });
      const session = await ensureSession();
      if (!session.ready) {
        dispatch({ type: "failed", id: item.id, error: session.message });
        return;
      }
      try {
        const again = await startVideoLinkDownload(item.url, saveDirRef.current, chosenName(item));
        if (again.status === "failed") dispatch({ type: "failed", id: item.id, error: again.error });
        else dispatch({ type: "jobStarted", id: item.id, job: again });
      } catch (reason) {
        dispatch({ type: "failed", id: item.id, error: cleanErrorMessage(reason) });
      }
      return;
    }
    dispatch({ type: "jobUpdate", id: item.id, job });
    if (job.status === "completed" && job.file) queueImport(item.id, job.file);
  }, [ensureSession, queueImport]);

  const polling = items.some((item) => isActive(item) && item.jobId);
  useEffect(() => {
    if (!polling) return;
    let waiting = false;
    const timer = window.setInterval(() => {
      if (waiting) return;
      waiting = true;
      const targets = itemsRef.current.filter((item) => isActive(item) && item.jobId);
      void Promise.all(targets.map(async (item) => {
        try {
          await onJob(item, await getVideoLinkJob(item.jobId));
        } catch (reason) {
          dispatch({ type: "failed", id: item.id, error: cleanErrorMessage(reason) });
        }
      })).finally(() => { waiting = false; });
    }, POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [polling, onJob]);

  const cancelJobs = useCallback(async (targets: QueueItem[]) => {
    await Promise.all(targets.filter((item) => item.jobId).map((item) => cancelVideoLinkJob(item.jobId).catch(() => undefined)));
  }, []);

  useEffect(() => () => {
    // Leaving the dialog must not leave downloads running that nobody can see.
    void cancelJobs(itemsRef.current.filter(isActive));
  }, [cancelJobs]);

  const removeItem = async (item: QueueItem) => {
    if (isActive(item)) await cancelJobs([item]);
    dispatch({ type: "remove", id: item.id });
  };

  const cancelAll = async () => {
    const active = itemsRef.current.filter(isActive);
    await cancelJobs(active);
    for (const item of active) dispatch({ type: "cancelled", id: item.id });
  };

  const close = () => {
    if (closing.current) return;
    closing.current = true;
    void cancelJobs(itemsRef.current.filter(isActive)).finally(onClose);
  };

  const chooseFolder = async () => {
    try {
      const folder = await bridge?.selectFolder?.(saveDirRef.current || defaultDir || undefined);
      if (folder) { setSaveDir(folder); setNote(""); }
    } catch (reason) {
      setNote(cleanErrorMessage(reason));
    }
  };

  const paste = async () => {
    try {
      const pasted = await navigator.clipboard.readText();
      if (pasted.trim()) {
        setNote("");
        setText((current) => (current ? `${current}\n${pasted}` : pasted));
      }
    } catch {
      setNote(l(
        "Không đọc được clipboard. Hãy dán link bằng Ctrl + V.",
        "Cannot read the clipboard. Paste the links with Ctrl + V.",
        "无法读取剪贴板，请使用 Ctrl + V 粘贴链接。",
      ));
    }
  };

  // Right click in the box: cut / copy / paste, as in any text field.
  const [menu, setMenu] = useState<{ x: number; y: number; hasSelection: boolean } | null>(null);
  useEffect(() => {
    if (!menu) return;
    const closeMenu = () => setMenu(null);
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") { event.stopPropagation(); closeMenu(); } };
    window.addEventListener("pointerdown", closeMenu);
    window.addEventListener("blur", closeMenu);
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("pointerdown", closeMenu);
      window.removeEventListener("blur", closeMenu);
      window.removeEventListener("keydown", onKey, true);
    };
  }, [menu]);
  const menuAction = async (action: "cut" | "copy" | "paste") => {
    const input = inputRef.current;
    setMenu(null);
    if (!input) return;
    const from = input.selectionStart;
    const to = input.selectionEnd;
    if (action === "paste") {
      try {
        const pasted = await navigator.clipboard.readText();
        if (!pasted) return;
        setNote("");
        setText((current) => `${current.slice(0, from)}${pasted}${current.slice(to)}`);
      } catch {
        setNote(l(
          "Không đọc được clipboard. Hãy dán link bằng Ctrl + V.",
          "Cannot read the clipboard. Paste the links with Ctrl + V.",
          "无法读取剪贴板，请使用 Ctrl + V 粘贴链接。",
        ));
      }
      return;
    }
    if (from === to) return;
    try { await navigator.clipboard.writeText(input.value.slice(from, to)); } catch { return; }
    if (action === "cut") setText((current) => `${current.slice(0, from)}${current.slice(to)}`);
  };

  const finished = isFinished(summary);
  const downloading = summary.active + summary.importing;
  const summaryParts: string[] = [];
  if (summary.total) summaryParts.push(l(`${summary.total} video`, `${summary.total} video(s)`, `${summary.total} 个视频`));
  if (summary.ready) summaryParts.push(l(`${summary.ready} sẵn sàng`, `${summary.ready} ready`, `${summary.ready} 个就绪`));
  if (downloading) summaryParts.push(l(`${downloading} đang tải`, `${downloading} downloading`, `${downloading} 个下载中`));
  if (summary.done) summaryParts.push(l(`${summary.done} đã xong`, `${summary.done} done`, `${summary.done} 个完成`));
  if (summary.failed) summaryParts.push(l(`${summary.failed} lỗi`, `${summary.failed} failed`, `${summary.failed} 个失败`));

  const folderLabel = saveDir || defaultDir || l("Thư mục mặc định của ứng dụng", "The app's default folder", "应用默认文件夹");
  const removeLabel = (item: QueueItem) => (isActive(item)
    ? l("Huỷ tải video này", "Cancel this download", "取消此下载")
    : l("Bỏ khỏi danh sách", "Remove from the list", "从列表移除"));

  return createPortal(
    <div
      className="video-ai-dyna-media-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={l("Tải video từ link", "Download videos from links", "从链接下载视频")}
      onPointerDown={() => { if (!working) close(); }}
    >
      <div className="video-ai-mobile-upload-dialog video-ai-video-link-dialog" onPointerDown={(event) => event.stopPropagation()}>
        <header>
          <div>
            <strong>{l("Tải video từ link", "Download videos from links", "从链接下载视频")}</strong>
            <span>
              {onImport
                ? l("Dán một hoặc nhiều link. Video tải xong sẽ tự vào danh sách đăng", "Paste one or more links. Finished videos are added to the publish list", "粘贴一个或多个链接，下载完成的视频会自动进入媒体库")
                : l("Dán một hoặc nhiều link. Video tải xong sẽ lưu vào thư mục bên dưới", "Paste one or more links. Finished videos are saved to the folder below", "粘贴一个或多个链接，下载完成的视频会保存到下方文件夹")}
            </span>
          </div>
          <button type="button" onClick={close} aria-label={l("Đóng", "Close", "关闭")}><X size={15} /></button>
        </header>

        <div className="video-ai-video-link-body">
          <label className="video-ai-video-link-field">
            <Link2 size={14} />
            <textarea
              ref={inputRef}
              autoFocus
              rows={items.length ? 1 : 2}
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder={l("Dán link video vào đây, mỗi link một dòng", "Paste video links here, one per line", "在此粘贴视频链接，每行一个")}
              spellCheck={false}
              aria-label={l("Link video", "Video links", "视频链接")}
              onContextMenu={(event) => {
                event.preventDefault();
                event.currentTarget.focus();
                const { selectionStart, selectionEnd } = event.currentTarget;
                setMenu({ x: event.clientX, y: event.clientY, hasSelection: selectionStart !== selectionEnd });
              }}
            />
            <button type="button" onClick={() => void paste()} title={l("Dán từ clipboard", "Paste from clipboard", "从剪贴板粘贴")}>
              <Clipboard size={14} />
              <span>{l("Dán", "Paste", "粘贴")}</span>
            </button>
          </label>
          {menu && (
            <div
              className="video-ai-video-link-menu"
              role="menu"
              style={{ left: Math.min(menu.x, window.innerWidth - 150), top: Math.min(menu.y, window.innerHeight - 110) }}
              onPointerDown={(event) => { event.stopPropagation(); event.nativeEvent.stopImmediatePropagation(); }}
              onContextMenu={(event) => event.preventDefault()}
            >
              <button type="button" role="menuitem" disabled={!menu.hasSelection} onClick={() => void menuAction("cut")}>{l("Cắt", "Cut", "剪切")}</button>
              <button type="button" role="menuitem" disabled={!menu.hasSelection} onClick={() => void menuAction("copy")}>{l("Sao chép", "Copy", "复制")}</button>
              <button type="button" role="menuitem" onClick={() => void menuAction("paste")}>{l("Dán", "Paste", "粘贴")}</button>
            </div>
          )}

          {!items.length && !text.trim() && (
            <p className="video-ai-video-link-hint">
              {l(
                "Hỗ trợ YouTube, TikTok, Douyin, Facebook, Bilibili, Instagram, Threads, X và Streamable. Mỗi link là một video công khai.",
                "Supports YouTube, TikTok, Douyin, Facebook, Bilibili, Instagram, Threads, X and Streamable. Each link is one public video.",
                "支持 YouTube、TikTok、抖音、Facebook、Bilibili、Instagram、Threads、X 和 Streamable，每个链接对应一个公开视频。",
              )}
            </p>
          )}
          {unsupportedText && (
            <p className="video-ai-video-link-message error">
              {l(
                "Link này chưa được hỗ trợ. Hãy dán link trực tiếp tới một video.",
                "This link is not supported. Paste a direct link to one video.",
                "不支持此链接，请粘贴指向单个视频的直接链接。",
              )}
            </p>
          )}
          {note && <p className="video-ai-video-link-message error" role="alert">{note}</p>}
          {sessionBusy && (
            <div className="video-ai-video-link-status" role="status">
              <LoaderCircle size={16} className="spin" />
              {l(
                "Đang tạo phiên Douyin. Nếu có cửa sổ xác minh hiện ra, hãy hoàn tất xác minh ở đó.",
                "Creating a Douyin session. If a verification window appears, complete it there.",
                "正在创建抖音会话。如出现验证窗口，请在其中完成验证。",
              )}
            </div>
          )}

          {items.length > 0 && (
            <ul className="video-ai-video-link-list" aria-label={l("Danh sách video", "Video list", "视频列表")}>
              {items.map((item) => (
                <li key={item.id} className={`video-ai-video-link-row ${item.status}`}>
                  <div className="video-ai-video-link-thumb">
                    {item.info?.thumbnail
                      ? <img src={item.info.thumbnail} alt="" referrerPolicy="no-referrer" />
                      : item.status === "inspecting" ? <LoaderCircle size={16} className="spin" /> : <Film size={18} />}
                  </div>
                  <div className="video-ai-video-link-details">
                    {item.status === "ready" && item.info ? (
                      <input
                        type="text"
                        className="video-ai-video-link-name"
                        value={item.name ?? item.info.title}
                        maxLength={150}
                        spellCheck={false}
                        onChange={(event) => dispatch({ type: "rename", id: item.id, name: event.target.value })}
                        onFocus={(event) => event.currentTarget.select()}
                        onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }}
                        title={l("Tên file sẽ lưu. Để trống để giữ tên gốc", "The name the file is saved under. Leave it empty to keep the original", "保存的文件名。留空则保留原名")}
                        aria-label={l("Tên video", "Video name", "视频名称")}
                      />
                    ) : (
                      <strong title={item.info?.title || item.url}>{item.name?.trim() || item.info?.title || item.url}</strong>
                    )}
                    <span>{rowMeta(item, l, Boolean(onImport))}</span>
                    {(item.status === "downloading" || item.status === "processing") && (
                      <div className="video-ai-video-link-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(item.progress)}>
                        <span style={{ width: `${item.progress}%` }} />
                      </div>
                    )}
                    {item.status === "error" && <em role="alert">{item.error}</em>}
                  </div>
                  <div className="video-ai-video-link-row-actions">
                    {item.status === "done" && item.filePath && typeof bridge?.revealFile === "function" && (
                      <button
                        type="button"
                        className="labeled"
                        onClick={() => void bridge.revealFile(item.filePath)}
                        title={l("Mở thư mục chứa video", "Show the video in its folder", "打开视频所在文件夹")}
                      >
                        <FolderOpen size={13} />
                        <span>{l("Mở thư mục", "Open folder", "打开文件夹")}</span>
                      </button>
                    )}
                    {item.status === "error" && (
                      <button type="button" onClick={() => dispatch({ type: "retry", id: item.id })} title={l("Thử lại", "Try again", "重试")} aria-label={l("Thử lại", "Try again", "重试")}>
                        <RotateCcw size={13} />
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={item.status === "importing"}
                      onClick={() => void removeItem(item)}
                      title={removeLabel(item)}
                      aria-label={removeLabel(item)}
                    >
                      <X size={13} />
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}

          <div className="video-ai-video-link-folder">
            <FolderOpen size={14} />
            <div>
              <small>{l("Lưu vào", "Save to", "保存到")}</small>
              <span title={folderLabel}>{folderLabel}</span>
            </div>
            {canPickFolder && (
              <div className="video-ai-video-link-folder-actions">
                <button type="button" onClick={() => void chooseFolder()}>{l("Chọn thư mục", "Choose folder", "选择文件夹")}</button>
              </div>
            )}
          </div>
        </div>

        <footer>
          <span>{summaryParts.length ? summaryParts.join("  ·  ") : l("Chỉ tải nội dung bạn có quyền sử dụng.", "Only download content you have the right to use.", "请仅下载你有权使用的内容。")}</span>
          <div className="video-ai-video-link-actions">
            {working && <button type="button" onClick={() => void cancelAll()}>{l("Huỷ tất cả", "Cancel all", "全部取消")}</button>}
            {!working && finished && summary.done > 0 && (
              <button type="button" onClick={() => inputRef.current?.focus()}>{l("Tải thêm", "Add more", "继续添加")}</button>
            )}
            {!working && !finished && <button type="button" onClick={close}>{l("Đóng", "Close", "关闭")}</button>}
            {canStart(summary) && (
              <button type="button" className="primary" onClick={() => void startAll()}>
                {summary.ready > 1
                  ? l(`Tải xuống (${summary.ready})`, `Download (${summary.ready})`, `下载 (${summary.ready})`)
                  : l("Tải xuống", "Download", "下载")}
              </button>
            )}
            {!working && finished && <button type="button" className="primary" onClick={close}>{l("Hoàn tất", "Done", "完成")}</button>}
          </div>
        </footer>
      </div>
    </div>,
    document.body,
  );
}

function rowMeta(item: QueueItem, l: Translate, toLibrary: boolean): string {
  switch (item.status) {
    case "inspecting":
      return l("Đang kiểm tra link...", "Checking the link...", "正在检查链接...");
    case "queued":
      return l("Đang chờ tới lượt", "Waiting for its turn", "排队等待中");
    case "downloading": {
      const percent = `${Math.round(item.progress)}%`;
      const sizes = item.totalBytes > 0 ? `${formatBytes(item.downloadedBytes)} / ${formatBytes(item.totalBytes)}` : "";
      const speed = item.speed > 0 ? `${formatBytes(item.speed)}/s` : "";
      return [percent, sizes, speed].filter(Boolean).join("  ·  ");
    }
    case "processing":
      return l("Đang xử lý file...", "Processing the file...", "正在处理文件...");
    case "importing":
      return l("Đang thêm vào danh sách đăng...", "Adding to the publish list...", "正在加入发布列表...");
    case "done":
      if (!toLibrary) {
        return item.hasAudio
          ? l("Đã lưu vào thư mục", "Saved to the folder", "已保存到文件夹")
          : l("Đã lưu vào thư mục (video không có tiếng)", "Saved to the folder (the video has no sound)", "已保存到文件夹（视频没有声音）");
      }
      return item.hasAudio
        ? l("Đã thêm vào danh sách đăng", "Added to the publish list", "已加入发布列表")
        : l("Đã thêm vào danh sách đăng (video không có tiếng)", "Added to the publish list (the video has no sound)", "已加入发布列表（视频没有声音）");
    default:
      return item.info ? [item.info.source, formatClock(item.info.duration), item.info.uploader].filter(Boolean).join("  ·  ") : "";
  }
}
