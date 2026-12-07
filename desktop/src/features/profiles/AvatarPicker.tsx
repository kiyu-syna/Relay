import { Camera, X } from "lucide-react";
import { useRef, useState } from "react";
import { useI18n } from "../../shared/i18n";

const SIZE = 128;

/** Crop an image file to a centred square and shrink it to a small JPEG data URL (about 5-15 KB). */
export async function shrinkImage(file: File, size = SIZE): Promise<string> {
  const bitmap = await createImageBitmap(file);
  try {
    const canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size;
    const context = canvas.getContext("2d");
    if (!context) throw new Error("Canvas không khả dụng");
    const side = Math.min(bitmap.width, bitmap.height);
    context.fillStyle = "#ffffff";
    context.fillRect(0, 0, size, size);
    context.drawImage(bitmap, (bitmap.width - side) / 2, (bitmap.height - side) / 2, side, side, 0, 0, size, size);
    return canvas.toDataURL("image/jpeg", 0.86);
  } finally {
    bitmap.close();
  }
}

interface AvatarPickerProps {
  id: string;
  avatar?: string;
  onChange(avatar: string): void;
}

/** The Profile picture in the editor header: click to choose an image, the cross removes it. */
export default function AvatarPicker({ id, avatar, onChange }: AvatarPickerProps) {
  const { l } = useI18n();
  const input = useRef<HTMLInputElement | null>(null);
  const [error, setError] = useState("");

  async function pick(file: File | undefined) {
    if (!file) return;
    setError("");
    if (!file.type.startsWith("image/")) {
      setError(l("Hãy chọn một file ảnh.", "Choose an image file.", "请选择图片文件。"));
      return;
    }
    try {
      onChange(await shrinkImage(file));
    } catch {
      setError(l("Không đọc được ảnh này.", "That image could not be read.", "无法读取该图片。"));
    }
  }

  return (
    <div className="avatar-picker">
      <button
        type="button"
        className={`avatar-button ${avatar ? "has-image" : ""}`}
        onClick={() => input.current?.click()}
        title={
          error ||
          (avatar
            ? l("Đổi ảnh hồ sơ", "Change the Profile picture", "更换头像")
            : l("Chọn ảnh hồ sơ", "Choose a Profile picture", "选择头像"))
        }
      >
        {avatar ? <img src={avatar} alt="" /> : <span>{id}</span>}
        <i className="avatar-overlay" aria-hidden="true">
          <Camera size={15} />
        </i>
      </button>
      {avatar && (
        <button
          type="button"
          className="avatar-remove"
          onClick={() => onChange("")}
          title={l("Xóa ảnh hồ sơ", "Remove the picture", "移除头像")}
          aria-label={l("Xóa ảnh hồ sơ", "Remove the picture", "移除头像")}
        >
          <X size={10} />
        </button>
      )}
      <input
        ref={input}
        type="file"
        accept="image/png,image/jpeg,image/webp,image/gif"
        hidden
        onChange={(event) => {
          void pick(event.target.files?.[0]);
          event.target.value = "";
        }}
      />
    </div>
  );
}
