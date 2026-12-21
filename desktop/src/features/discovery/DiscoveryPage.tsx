import { LogIn, Search, Send, Square, Wand2, X } from "lucide-react";
import { type KeyboardEvent, useEffect, useRef, useState } from "react";
import { request } from "../../shared/api/client";
import { EmptyState, SkeletonRows } from "../../shared/components/Common";
import { usePolling } from "../../shared/hooks/usePolling";
import { useI18n } from "../../shared/i18n";
import type { ProfileSummary } from "../../shared/types";
import {
  DEFAULT_FILTERS,
  type DiscoverySettings,
  type DiscoverySnapshot,
  filterVideos,
  loadFilters,
  nextSort,
  saveFilters,
  type Sort,
  sortVideos,
  type VideoFilters,
  videoLink,
  type DiscoveryVideo,
} from "./discoveryModel";
import { sendFilesToPublish } from "../publishing/incomingFiles";
import DouyinFilters from "./DouyinFilters";
import type { EditBatch } from "./EditBatches";
import { SettingsFrame } from "./EditSettings";
import { useDynaCut } from "../../shared/integrations/dynaCut";
import InstallDynaCut from "../../shared/integrations/InstallDynaCut";
import VideoPreview from "./VideoPreview";
import VideoTable from "./VideoTable";
import "../tracking/tracking.css";
import "./discovery.css";


const MAX_ROWS = 500;
const MAX_SELECTED = 50;

export default function DiscoveryPage({ onOpenPublish, savedOnly = false, onEditStarted, rerun, onRerunTaken, translateId, onTranslateTaken }: {
  onOpenPublish?(): void;
  savedOnly?: boolean;
  /** Start was pressed in the settings: the list of translated videos shows how far it is. */
  onEditStarted?(): void;
  /** A run picked in that list to be started again. */
  rerun?: EditBatch | null;
  onRerunTaken?(): void;
  /** A video just sent from the browser to be translated. */
  translateId?: string;
  onTranslateTaken?(): void;
}) {
  const { l } = useI18n();
  const dynaCut = useDynaCut();
  const snapshot = usePolling<DiscoverySnapshot>("/api/discovery", 3000);
  const profiles = usePolling<{ profiles: ProfileSummary[] }>("/api/profiles", 10_000);
  const [filters, setFilters] = useState<VideoFilters>(loadFilters);
  const [keyword, setKeyword] = useState("");
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [sort, setSort] = useState<Sort | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [watching, setWatching] = useState("");
  const [watched, setWatched] = useState("");
  // The edit asked for from the player. Its settings column opens on the click, before DynaCut has answered.
  const edits = usePolling<{ batches: EditBatch[] }>("/api/edit-batches", 1000);
  const [playerEditId, setPlayerEditId] = useState("");
  const [editOpen, setEditOpen] = useState(false);
  // Counts openings and closings, so an answer that arrives after a close is thrown away.
  const editAsk = useRef(0);
  const playerEdit = edits.data?.batches?.find((batch) => batch.id === playerEditId);
  const playerEditStatus = playerEdit?.status;
  const showSettingsRef = useRef<((batch: EditBatch) => void) | null>(null);
  const ready = Boolean(snapshot.data);
  useEffect(() => {
    if (!rerun || !ready) return;
    showSettingsRef.current?.(rerun);
    onRerunTaken?.();
  }, [rerun, ready]);
  const translateRef = useRef<((videoId: string) => void) | null>(null);
  useEffect(() => {
    if (!translateId || !ready || !dynaCut.loaded) return;
    translateRef.current?.(translateId);
    onTranslateTaken?.();
  }, [translateId, ready, dynaCut.loaded]);
  // The settings waiting for the next edit, loaded out of sight.
  const draft = edits.data?.batches?.find((batch) => batch.status === "setup" && !batch.started);

  /** Gets DynaCut's panel ready ahead of the click (Relay does it only for whoever has used it before). */
  function prepareSettings() {
    void Promise.resolve(request("/api/edit-batches", { method: "POST", body: { video_ids: [] } })).catch(() => undefined);
  }
  useEffect(() => {
    if (dynaCut.enabled) prepareSettings();
  }, [dynaCut.enabled]);

  useEffect(() => {
    if (!playerEditStatus || playerEditStatus === "setup") return;
    // Start was pressed: the player makes way for the percentages.
    setPlayerEditId("");
    setEditOpen(false);
    setSelected(new Set());
    setWatching("");
    prepareSettings();
    onEditStarted?.();
  }, [playerEditStatus]);

  const data = snapshot.data;
  if (!data) {
    return (
      <div className="page-stack discovery">
        {snapshot.error ? <EmptyState error message={snapshot.error} /> : <SkeletonRows />}
      </div>
    );
  }
  const { settings, status } = data;
  const working = status.busy;
  // Sorted before cutting to the visible rows, so the top of a sort is the true top.
  // The Saved tab is the same list and player over the kept videos, with nothing filtered out.
  const saved = new Map((data.saved || []).map((video) => [video.aweme_id, video]));
  const rows = savedOnly ? sortVideos([...saved.values()], sort) : sortVideos(filterVideos(data.videos, filters), sort);
  const visible = rows.slice(0, MAX_ROWS);
  // Only what is still listed can be sent, so a hidden row is never sent by surprise.
  const chosen = visible.filter((video) => selected.has(video.aweme_id));
  const watchIndex = watching ? visible.findIndex((video) => video.aweme_id === watching) : -1;
  const cannotScan = busy || working || !settings.profile_id || !settings.keywords.length;

  async function call(path: string, body?: unknown, method: "POST" | "PUT" = "POST") {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request(path, { method, body });
      await snapshot.refresh();
      return true;
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      return false;
    } finally {
      setBusy(false);
    }
  }

  const change = (changes: Partial<DiscoverySettings>) => call("/api/discovery/settings", changes, "PUT");
  const run = (action: string) => call("/api/discovery/run", { action });

  /** A scan replaces the list, so nothing chosen or sorted is carried over. */
  function scan() {
    setSelected(new Set());
    setSort(null);
    setWatched("");
    void run("search");
  }

  function setFilter(changes: Partial<VideoFilters>) {
    const next = { ...filters, ...changes };
    setFilters(next);
    saveFilters(next);
  }

  async function addKeyword() {
    const word = keyword.trim();
    if (!word || busy || working) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await request<{ keyword: string }>("/api/discovery/translate-keyword", {
        method: "POST",
        body: { keyword: word },
      });
      const translated = result.keyword.trim();
      if (!translated) throw new Error(l("Không dịch được từ khóa.", "Could not translate the keyword.", "无法翻译关键词。"));
      await request("/api/discovery/settings", {
        method: "PUT",
        body: { keywords: [...settings.keywords, translated] },
      });
      setKeyword("");
      if (settings.profile_id) {
        setSelected(new Set());
        setSort(null);
        setWatched("");
        await request("/api/discovery/run", { method: "POST", body: { action: "search" } });
      }
      await snapshot.refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  }

  function onKeywordKey(event: KeyboardEvent<HTMLInputElement>) {
    // Enter that confirms a pinyin or Vietnamese IME word must not add a half-typed keyword.
    if (event.key === "Enter" && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void addKeyword();
    }
  }

  function toggle(id: string) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else if (next.size < MAX_SELECTED) next.add(id);
      return next;
    });
  }

  async function sendToPublish() {
    const sent = await call("/api/discovery/send-to-publish", { video_ids: chosen.map((video) => video.aweme_id) });
    if (!sent) return;
    setSelected(new Set());
    setNotice(
      l(
        "Đã tạo bản nháp ở trang Đăng bài. Chưa có gì được đăng.",
        "A draft is waiting on the Publish page. Nothing has been published.",
        "已在发布页生成草稿，尚未发布任何内容。",
      ),
    );
    onOpenPublish?.();
  }

  const chosenIds = chosen.map((video) => video.aweme_id);
  // From the player: what is selected and the video being watched.
  const watchEditIds = [...new Set([...chosenIds, watching])].slice(0, MAX_SELECTED);

  /** Shows the settings column now; the videos are downloaded only after Start is pressed in it. */
  async function autoEdit(ids: string[]) {
    const ask = ++editAsk.current;
    setEditOpen(true);
    setPlayerEditId("");
    setError("");
    setNotice("");
    try {
      const made = await request<{ id: string }>("/api/edit-batches", { method: "POST", body: { video_ids: ids } });
      if (!made?.id || ask !== editAsk.current) return;
      setPlayerEditId(made.id);
      await edits.refresh();
    } catch (caught) {
      // Without the settings column to wait in, the error shows on the page.
      setError(caught instanceof Error ? caught.message : String(caught));
      setEditOpen(false);
      setWatching("");
    }
  }

  /** The same from the table: the player opens on the first video chosen. */
  function autoEditChosen() {
    watch(chosenIds[0]);
    void autoEdit(chosenIds);
  }

  translateRef.current = (videoId) => {
    // It was kept a moment ago, so the list may not have it yet.
    void snapshot.refresh();
    watch(videoId);
    if (dynaCut.enabled) void autoEdit([videoId]);
    else setNotice(l("Muốn dịch video, hãy bật tích hợp DynaCut trong Cài đặt.", "To translate videos, turn on the DynaCut integration in Settings.", "如需翻译视频，请在设置中开启 DynaCut 集成。"));
  };

  /** From the list of edits: the settings of what is left over. */
  async function showSettings(batch: EditBatch) {
    editAsk.current += 1;
    if (!(await call(`/api/edit-batches/${batch.id}/open`))) return;
    setEditOpen(true);
    setPlayerEditId(batch.id);
    const pending = batch.videos.find((video) => video.state !== "done");
    if (pending && visible.some((video) => video.aweme_id === pending.video_id)) watch(pending.video_id);
    await edits.refresh();
  }

  showSettingsRef.current = (batch) => void showSettings(batch);

  /** The panel stays loaded for next time. */
  function closeSettings() {
    editAsk.current += 1;
    setPlayerEditId("");
    setEditOpen(false);
  }

  // Until the click has been answered, the waiting panel is the one to show.
  const shownEdit = playerEditId ? playerEdit : draft;
  const panelUrl = shownEdit?.status === "setup" ? shownEdit.panel_url || "" : "";

  function toggleSaved(video: DiscoveryVideo) {
    if (!saved.has(video.aweme_id)) return void call(`/api/discovery/saved/${video.aweme_id}`);
    const warning = l("Bỏ lưu video này và xóa bản đã tải về máy?", "Remove this video and delete its downloaded copy?", "取消收藏并删除已下载的文件？");
    if (!window.confirm(warning)) return;
    void request(`/api/discovery/saved/${video.aweme_id}`, { method: "DELETE" })
      .then(() => snapshot.refresh())
      .catch((caught: unknown) => setError(String(caught)));
  }

  function publishEdited(paths: string[]) {
    sendFilesToPublish(paths);
    onOpenPublish?.();
  }

  function openLink(url: string) {
    void window.dyna?.openExternal(url).catch((caught: unknown) => setError(String(caught)));
  }

  function watch(id: string) {
    setWatching(id);
    setWatched(id);
  }

  function step(by: -1 | 1) {
    const next = visible[watchIndex + by];
    if (next) watch(next.aweme_id);
  }

  /** Back to the table. It moves only when the video looked at last is out of sight. */
  function stopWatching() {
    setWatching("");
    document.querySelector(`.disc-table tr[data-id="${watched}"]`)?.scrollIntoView?.({ block: "nearest" });
  }

  const numberFilter = (value: string) => Math.max(0, Number(value) || 0);

  return (
    <div className="page-stack discovery">
      {!savedOnly && (
      <>
      <section className="section">
        <div className="disc-setup">
          <b className="disc-label">{l("Chọn Profile đã đăng nhập Douyin", "Profile signed in to Douyin", "已登录抖音的配置文件")}</b>
          <select
            className="disc-profile"
            aria-label={l("Profile dùng để quét", "Profile used to browse", "用于浏览的配置文件")}
            title={l("Profile dùng để quét", "Profile used to browse", "用于浏览的配置文件")}
            value={settings.profile_id}
            disabled={busy || working}
            onChange={(event) => void change({ profile_id: event.target.value })}
          >
            <option value="">{l("— Chọn Profile —", "— Choose a profile —", "— 选择配置文件 —")}</option>
            {(profiles.data?.profiles || []).map((profile) => (
              <option key={profile.id} value={profile.id}>
                {profile.id} · {profile.name}
              </option>
            ))}
          </select>
          <button
            className="small-button"
            disabled={busy || working || !settings.profile_id}
            onClick={() => void run("login")}
            aria-label={l("Đăng nhập Douyin", "Sign in to Douyin", "登录抖音")}
            title={l("Đăng nhập Douyin: mở cửa sổ để bạn tự quét QR", "Sign in to Douyin: scan the QR in the window", "登录抖音：打开窗口扫码")}
          >
            <LogIn size={13} />
          </button>
          <div className="disc-keywords">
            <b>{l("Từ khóa tìm kiếm", "Search keywords", "搜索关键词")}</b>
            {settings.keywords.map((word) => (
              <span key={word} className="disc-chip">
                {word}
                <button
                  aria-label={`${l("Xóa từ khóa", "Remove keyword", "删除关键词")} ${word}`}
                  disabled={busy}
                  onClick={() => void change({ keywords: settings.keywords.filter((item) => item !== word) })}
                >
                  <X size={11} />
                </button>
              </span>
            ))}
            <input
              value={keyword}
              maxLength={60}
              disabled={busy || working}
              onChange={(event) => setKeyword(event.target.value)}
              onKeyDown={onKeywordKey}
              placeholder={l("Nhập tiếng Việt hoặc tiếng Trung rồi Enter để tìm", "Type Vietnamese or Chinese, then Enter to search", "输入越南语或中文后回车搜索")}
              aria-label={l("Thêm từ khóa", "Add keyword", "添加关键词")}
            />
            {working ? (
              <button className="small-button danger" disabled={busy} onClick={() => void call("/api/discovery/stop")}>
                <Square size={13} /> {l("Dừng", "Stop", "停止")}
              </button>
            ) : (
              <button className="small-button success" disabled={cannotScan} onClick={scan}>
                <Search size={14} /> {l("Quét video", "Scan videos", "扫描视频")}
              </button>
            )}
          </div>
        </div>
        <div className="disc-options">
          <DouyinFilters settings={settings} disabled={working} onChange={(changes) => void change(changes)} />
          <label className="disc-inline">
            {l("Tự quét", "Auto scan", "自动扫描")}
            <select
              className={settings.auto_enabled ? "on" : ""}
              value={settings.auto_enabled ? settings.search_hours : 0}
              disabled={busy || !settings.profile_id}
              onChange={(event) => {
                const hours = Number(event.target.value);
                void change(hours ? { auto_enabled: true, search_hours: hours } : { auto_enabled: false });
              }}
            >
              <option value={0}>{l("Tắt", "Off", "关闭")}</option>
              {[1, 2, 3, 4, 6].map((hours) => (
                <option key={hours} value={hours}>
                  {l(`Mỗi ${hours} giờ`, `Every ${hours} h`, `每 ${hours} 小时`)}
                </option>
              ))}
            </select>
          </label>
        </div>
        {(error || status.error) && <div className="action-error">{error || status.error}</div>}
        {notice && <div className="disc-notice">{notice}</div>}
        {/* Shown while running too: it is where the app asks for a captcha to be solved. */}
        {!status.error && status.message && <div className="disc-last">{status.message}</div>}
      </section>
      </>
      )}
      {savedOnly && error && <div className="action-error">{error}</div>}

      <section className="section disc-list">
        <div className="disc-filters">
          {!savedOnly && (
          <>
          <label className="disc-inline">
            {l("Like từ", "Min likes", "最低点赞")}
            <input type="number" min={0} value={filters.minLikes || ""} placeholder="0" onChange={(event) => setFilter({ minLikes: numberFilter(event.target.value) })} />
          </label>
          <label className="disc-inline">
            {l("Dài từ", "Length from", "时长从")}
            <input type="number" min={0} value={filters.minSeconds || ""} placeholder="0" onChange={(event) => setFilter({ minSeconds: numberFilter(event.target.value) })} />
            {l("đến", "to", "到")}
            <input type="number" min={0} value={filters.maxSeconds || ""} placeholder="∞" onChange={(event) => setFilter({ maxSeconds: numberFilter(event.target.value) })} />
            {l("giây", "s", "秒")}
          </label>
          <label className="disc-check">
            <input type="checkbox" checked={filters.verticalOnly} onChange={(event) => setFilter({ verticalOnly: event.target.checked })} />
            {l("Chỉ video dọc", "Vertical only", "仅竖屏")}
          </label>
          <label className="disc-check">
            <input type="checkbox" checked={filters.hideUsed} onChange={(event) => setFilter({ hideUsed: event.target.checked })} />
            {l("Ẩn video đã dùng", "Hide used", "隐藏已用")}
          </label>
          <button className="small-button" onClick={() => setFilter(DEFAULT_FILTERS)}>
            {l("Xóa lọc", "Reset", "重置")}
          </button>
          </>
          )}
          <span className="disc-count">
            {savedOnly
              ? l(`Đã lưu ${rows.length} video`, `${rows.length} saved videos`, `已收藏 ${rows.length} 个视频`)
              : l(`Khớp ${rows.length} video`, `${rows.length} videos match`, `匹配 ${rows.length} 个视频`)}
            {rows.length > MAX_ROWS && ` · ${l(`hiện ${MAX_ROWS}`, `showing ${MAX_ROWS}`, `显示 ${MAX_ROWS}`)}`}
          </span>
          {dynaCut.enabled && (
            <button className="small-button primary" disabled={busy || !chosen.length} onClick={() => void autoEditChosen()}>
              <Wand2 size={13} /> {l("Dịch video tự động", "Auto translate", "自动翻译视频")} ({chosen.length})
            </button>
          )}
          <InstallDynaCut />
          <button className="small-button primary" disabled={busy || !chosen.length} onClick={() => (savedOnly ? publishEdited(chosen.flatMap((video) => video.saved_path || [])) : void sendToPublish())}>
            <Send size={13} /> {l("Đưa vào Đăng bài", "Send to Publish", "添加到发布")} ({chosen.length})
          </button>
        </div>
        {!visible.length ? (
          <EmptyState
            message={
              savedOnly
                ? l("Chưa lưu video nào. Bấm nút lưu trên từng dòng ở tab Khám phá.", "Nothing saved yet. Use the save button on a row in Discover.", "还没有收藏。")
                : data.videos.length
                ? l("Không có video khớp bộ lọc.", "No videos match the filters.", "没有符合筛选的视频。")
                : working
                  ? l("Đang quét…", "Scanning…", "扫描中…")
                  : l("Chưa có dữ liệu. Hãy bấm nút quét ở trên.", "Nothing yet. Use a scan button above.", "暂无数据。")
            }
          />
        ) : (
          <VideoTable
            videos={visible}
            selected={selected}
            sort={sort}
            onSort={(key) => setSort((current) => nextSort(current, key))}
            onToggle={toggle}
            onWatch={watch}
            watchedId={watching}
            saved={saved}
            onSave={toggleSaved}
            onRetry={(id) => void call(`/api/discovery/saved/${id}`)}
          />
        )}
      </section>

      {(watchIndex >= 0 || editOpen || panelUrl) && (
        <VideoPreview
          onOpenQueue={onOpenPublish}
          video={watchIndex >= 0 ? visible[watchIndex] : null}
          localPath={saved.get(watching)?.saved_path || ""}
          index={watchIndex}
          total={visible.length}
          picked={selected.has(watching)}
          pickedCount={chosen.length}
          maxPicked={MAX_SELECTED}
          onStep={step}
          onToggle={() => toggle(watching)}
          editCount={watchEditIds.length}
          editing={editOpen}
          editedPath={
            edits.data?.batches
              ?.flatMap((batch) => batch.videos)
              .find((video) => video.video_id === watching && video.state === "done")?.output_path || ""
          }
          settings={
            (editOpen || panelUrl) && (
              <SettingsFrame url={panelUrl} note={shownEdit?.message} hidden={!editOpen} onClose={closeSettings} />
            )
          }
          busy={busy || editOpen}
          onAutoEdit={dynaCut.enabled ? () => void autoEdit(watchEditIds) : undefined}
          onClose={() => {
            closeSettings();
            stopWatching();
          }}
          onOpenExternal={() => {
            document.querySelector<HTMLVideoElement>(".disc-stage video")?.pause();
            openLink(videoLink(watching));
          }}
        />
      )}
    </div>
  );
}
