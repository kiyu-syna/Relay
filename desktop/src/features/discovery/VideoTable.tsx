import {
  ArrowDown,
  ArrowUp,
  Bookmark,
  Copy,
  Heart,
  Play,
  RectangleHorizontal,
  RectangleVertical,
  Share2,
} from "lucide-react";
import type { ReactNode } from "react";
import { useI18n } from "../../shared/i18n";
import { LocalVideoThumb } from "../publishing/LocalVideoThumb";
import { compactNumber, type DiscoveryVideo, sinceText, type Sort, type SortKey, videoLink } from "./discoveryModel";

/** Videos younger than this get their age highlighted. */
const FRESH_HOURS = 6;

/** Four strengths of one colour, so the best share levels stand out without reading them. */
interface VideoTableProps {
  videos: DiscoveryVideo[];
  selected: Set<string>;
  sort: Sort | null;
  onSort(key: SortKey): void;
  onToggle(id: string): void;
  onWatch(id: string): void;
  /** The video being watched, "" when none is. */
  watchedId: string;
  /** The kept videos by id. */
  saved: Map<string, DiscoveryVideo>;
  /** Keeps the video, or drops it when it is already kept. */
  onSave(video: DiscoveryVideo): void;
  /** Downloads a kept video again after it failed. */
  onRetry(id: string): void;
}

export default function VideoTable({ videos, selected, sort, onSort, onToggle, onWatch, watchedId, saved, onSave, onRetry }: VideoTableProps) {
  const { l } = useI18n();

  function header(key: SortKey, label: string, icon?: ReactNode, className = "", title = "") {
    const active = sort?.key === key;
    return (
      <th className={`disc-num ${className}`} aria-sort={active ? (sort.descending ? "descending" : "ascending") : "none"}>
        <button
          type="button"
          className={active ? "on" : ""}
          title={title || l("Bấm để sắp xếp", "Click to sort", "点击排序")}
          onClick={() => onSort(key)}
        >
          {icon}
          <span>{label}</span>
          {active && (sort.descending ? <ArrowDown size={12} /> : <ArrowUp size={12} />)}
        </button>
      </th>
    );
  }

  return (
    <div className="table-wrap disc-scroll">
      <table className="disc-table">
        <thead>
          <tr>
            <th className="disc-pick" />
            <th className="disc-video-col">Video</th>
            {header("likes", "Like", <Heart size={13} />, "like")}
            {header("shares", "Share", <Share2 size={13} />, "share")}
            {header("collects", l("Lưu", "Saves", "收藏"), <Bookmark size={13} />, "save")}
            {header(
              "rate",
              l("Tương tác /giờ", "Engagement /h", "每小时互动"),
              undefined,
              "",
              l(
                "Trung bình mỗi giờ từ lúc đăng (share, lưu, bình luận, like có trọng số). Bấm để sắp xếp",
                "Weighted engagement per hour since posting. Click to sort",
                "发布以来每小时加权互动",
              ),
            )}
            {header("create_time", l("Đăng", "Posted", "发布于"))}
            <th className="disc-num">{l("Dài", "Length", "时长")}</th>
            <th className="disc-actions-col">{l("Thao tác", "Actions", "操作")}</th>
          </tr>
        </thead>
        <tbody>
          {videos.map((video) => {
            const picked = selected.has(video.aweme_id);
            const vertical = video.height > video.width;
            const fresh = Date.now() / 1000 - video.create_time < FRESH_HOURS * 3600;
            // Kept from the browser without the page's data: those numbers are unknown, not zero.
            const known = video.create_time > 0 || video.likes + video.shares + video.collects > 0;
            const count = (value: number) => (known ? compactNumber(value) : "-");
            const file = saved.get(video.aweme_id)?.saved_path;
            return (
              <tr
                key={video.aweme_id}
                data-id={video.aweme_id}
                // The whole row opens the video; the tick box and the buttons keep their own click.
                onClick={(event) => {
                  if (!(event.target as Element).closest("button, input, .disc-pick, .disc-actions-col")) onWatch(video.aweme_id);
                }}
                className={`${picked ? "picked" : ""}${watchedId === video.aweme_id ? " watched" : ""}`}
              >
                <td className="disc-pick">
                  <input
                    type="checkbox"
                    checked={picked}
                    onChange={() => onToggle(video.aweme_id)}
                    aria-label={`${l("Chọn video", "Select video", "选择视频")} ${video.aweme_id}`}
                  />
                </td>
                <td className="disc-video-col">
                  <div className="disc-video">
                    {!video.cover_url && file ? (
                      <LocalVideoThumb path={file} title={l("Xem video", "Watch", "观看")} onOpen={() => onWatch(video.aweme_id)} />
                    ) : (
                      <button type="button" className="disc-cover" onClick={() => onWatch(video.aweme_id)} title={l("Xem video", "Watch", "观看")}>
                        {video.cover_url ? <img src={video.cover_url} alt="" loading="lazy" referrerPolicy="no-referrer" /> : <i />}
                      </button>
                    )}
                    <div>
                      <p title={video.desc_vi ? `${video.desc_vi}\n\n${video.desc}` : video.desc}>{video.desc_vi || video.desc || "-"}</p>
                      <small>
                        <span className="disc-author">{video.author}</span>
                        {video.width > 0 && video.height > 0 && (
                          <span className="disc-tag" title={vertical ? l("Video dọc", "Vertical", "竖屏") : l("Video ngang", "Wide", "横屏")}>
                            {vertical ? <RectangleVertical size={11} /> : <RectangleHorizontal size={11} />}
                            {vertical ? l("Dọc", "Vertical", "竖屏") : l("Ngang", "Wide", "横屏")}
                          </span>
                        )}
                        {video.already_used && <span className="disc-tag used">{l("Đã dùng", "Used", "已使用")}</span>}
                        {saved.get(video.aweme_id)?.save_state === "downloading" && (
                          <span className="disc-tag">{l("Đang tải", "Downloading", "下载中")} {saved.get(video.aweme_id)?.save_progress}%</span>
                        )}
                        {saved.get(video.aweme_id)?.save_state === "failed" && (
                          <button type="button" className="disc-tag failed" onClick={() => onRetry(video.aweme_id)}>
                            {l("Tải lỗi, bấm tải lại", "Download failed, retry", "下载失败，重试")}
                          </button>
                        )}
                      </small>
                    </div>
                  </div>
                </td>
                <td className="disc-num disc-metric like">{count(video.likes)}</td>
                <td className="disc-num disc-metric share">{count(video.shares)}</td>
                <td className="disc-num disc-metric save">{count(video.collects)}</td>
                <td className="disc-num disc-rate">{count(video.rate)}</td>
                <td className="disc-num">
                  <span className={fresh ? "disc-age fresh" : "disc-age"}>{video.create_time > 0 ? sinceText(video.create_time, l) : "-"}</span>
                </td>
                <td className="disc-num disc-soft">{video.duration_s > 0 ? `${Math.round(video.duration_s)}s` : "-"}</td>
                <td className="disc-actions-col">
                  <div className="row-actions">
                    <button className="small-button" onClick={() => onWatch(video.aweme_id)}>
                      <Play size={13} /> {l("Xem", "Watch", "观看")}
                    </button>
                    <button
                      className={`small-button disc-save-button${saved.has(video.aweme_id) ? " on" : ""}`}
                      aria-pressed={saved.has(video.aweme_id)}
                      aria-label={saved.has(video.aweme_id) ? l("Bỏ lưu", "Remove from saved", "取消收藏") : l("Lưu video", "Save video", "收藏视频")}
                      title={saved.has(video.aweme_id) ? l("Bỏ lưu", "Remove from saved", "取消收藏") : l("Lưu video", "Save video", "收藏视频")}
                      onClick={() => onSave(video)}
                    >
                      <Bookmark size={13} fill={saved.has(video.aweme_id) ? "currentColor" : "none"} />
                    </button>
                    <button
                      className="small-button"
                      aria-label={l("Sao chép link", "Copy link", "复制链接")}
                      title={l("Sao chép link", "Copy link", "复制链接")}
                      onClick={() => void navigator.clipboard?.writeText(videoLink(video.aweme_id)).catch(() => undefined)}
                    >
                      <Copy size={13} />
                    </button>
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
