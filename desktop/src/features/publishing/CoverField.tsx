import { Check, ImagePlus, Minus, X } from "lucide-react";
import { useEffect, useState } from "react";
import { PlatformLogo } from "../../shared/components/PlatformLogo";
import { useI18n } from "../../shared/i18n";
import type { PlatformKey } from "../../shared/types";
import { isCoverFile, uploadLocalCover } from "./ingest/uploadLocalFile";
import { useFileDrop } from "./ingest/useFileDrop";
import { localImageUrl } from "./LocalVideoThumb";

/** Which platforms take the custom cover; the others keep the one they pick themselves. */
const COVER_PLATFORMS: Array<{ platform: PlatformKey; supported: boolean }> = [
  { platform: "tiktok", supported: true },
  { platform: "youtube", supported: true },
  { platform: "facebook", supported: true },
  { platform: "instagram", supported: true },
  { platform: "x", supported: false },
  { platform: "threads", supported: false },
];

/** Optional cover image for one video. Leave it empty to use each platform's own default cover. */
export function CoverField({ value, onChange }: { value: string; onChange(next: string): void }) {
  const { l } = useI18n();
  const [src, setSrc] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    if (!value) {
      setSrc("");
      return;
    }
    localImageUrl(value)
      .then((url) => alive && setSrc(url))
      .catch(() => alive && setSrc(""));
    return () => {
      alive = false;
    };
  }, [value]);

  const pick = async () => {
    setError("");
    const chosen = await window.dyna?.selectImage?.();
    if (chosen) onChange(chosen);
  };
  const { dragging, handlers } = useFileDrop((files) => {
    const image = files.find(isCoverFile);
    if (!image) {
      setError(
        l("Chỉ nhận ảnh .jpg, .png hoặc .webp.", "Only .jpg, .png or .webp images.", "仅支持 .jpg、.png、.webp 图片。"),
      );
      return;
    }
    setError("");
    uploadLocalCover(image)
      .then(onChange)
      .catch((caught: unknown) => setError(caught instanceof Error ? caught.message : String(caught)));
  });
  const name = value.split(/[\\/]/).pop() || "";
  return (
    <div className={`pc-cover ${dragging ? "dragging" : ""}`} {...handlers}>
      <button type="button" className={`pc-cover-box ${value ? "has" : ""}`} onClick={() => void pick()} title={name}>
        {value && src ? <img src={src} alt="" /> : <ImagePlus size={20} />}
      </button>
      <div className="pc-cover-text">
        <strong>{value ? name : l("Chưa chọn ảnh bìa", "No cover chosen", "未选择封面")}</strong>
        <small>
          {value
            ? l(
                "Bấm ảnh để đổi, hoặc kéo ảnh khác vào đây.",
                "Click the image to change it, or drop another here.",
                "点击图片更换，或拖入新图片。",
              )
            : l(
                "Không bắt buộc: để trống thì mỗi nền tảng tự dùng ảnh bìa mặc định. Kéo ảnh vào đây hoặc bấm Chọn ảnh.",
                "Optional: leave empty to use each platform's default cover. Drop an image here or click Choose image.",
                "可选：留空则各平台使用默认封面。将图片拖到此处，或点击选择图片。",
              )}
        </small>
        <small>
          {l(
            "YouTube chỉ nhận ảnh bìa khi kênh đã xác minh số điện thoại.",
            "YouTube keeps a custom cover only on channels with a verified phone number.",
            "仅当频道已验证手机号时，YouTube 才会保留自定义封面。",
          )}
        </small>
        <span className="pc-cover-platforms">
          {COVER_PLATFORMS.map(({ platform, supported }) => (
            <span
              key={platform}
              className={supported ? "yes" : "no"}
              title={
                supported
                  ? l("Dùng ảnh bìa riêng", "Uses the custom cover", "使用自定义封面")
                  : l("Giữ ảnh bìa mặc định", "Keeps its default cover", "使用默认封面")
              }
            >
              <PlatformLogo platform={platform} size={12} />
              {supported ? <Check size={11} /> : <Minus size={11} />}
            </span>
          ))}
        </span>
        {error && <small className="pc-cover-error">{error}</small>}
        <span className="pc-cover-actions">
          <button type="button" className="small-button" onClick={() => void pick()}>
            {value ? l("Đổi ảnh", "Change", "更换") : l("Chọn ảnh", "Choose image", "选择图片")}
          </button>
          {value && (
            <button type="button" className="small-button" onClick={() => onChange("")}>
              <X size={12} /> {l("Bỏ ảnh", "Remove", "移除")}
            </button>
          )}
        </span>
      </div>
    </div>
  );
}
