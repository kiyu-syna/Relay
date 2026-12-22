import { ChevronLeft, Image as ImageIcon, Plus, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useI18n } from "../../shared/i18n";
import { localImageUrl } from "./LocalVideoThumb";
import { fileName, MAX_PHOTOS } from "./utils";

/** A picture on this computer, shown through the app (a page cannot read a file path itself). */
export function LocalPhoto({ path, onRatio }: { path: string; onRatio?: (ratio: number) => void }) {
  const [src, setSrc] = useState("");
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let alive = true;
    setSrc("");
    setFailed(false);
    localImageUrl(path)
      .then((url) => alive && setSrc(url))
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, [path]);
  if (failed || !src) return <ImageIcon size={20} aria-label={fileName(path)} />;
  return (
    <img
      src={src}
      alt={fileName(path)}
      onError={() => setFailed(true)}
      onLoad={(event) => {
        const { naturalWidth, naturalHeight } = event.currentTarget;
        if (naturalWidth && naturalHeight) onRatio?.(naturalWidth / naturalHeight);
      }}
    />
  );
}

/** The pictures of one photo post: their order is the order they are published in. */
export function PhotoStrip({
  images,
  onChange,
  onAdd,
}: {
  images: string[];
  onChange: (images: string[]) => void;
  onAdd: () => void;
}) {
  const { l } = useI18n();
  return (
    <ul className="pc-photos">
      {images.map((path, index) => (
        <li key={path} title={fileName(path)}>
          <LocalPhoto path={path} />
          <span className="pc-photo-number">{index + 1}</span>
          {index > 0 && (
            <button
              type="button"
              className="pc-photo-left"
              aria-label={l(`Đưa ảnh ${index + 1} lên trước`, `Move photo ${index + 1} earlier`, `将第 ${index + 1} 张前移`)}
              onClick={() => {
                const next = [...images];
                [next[index - 1], next[index]] = [next[index], next[index - 1]];
                onChange(next);
              }}
            >
              <ChevronLeft size={12} />
            </button>
          )}
          <button
            type="button"
            className="pc-photo-remove"
            aria-label={l(`Bỏ ảnh ${index + 1}`, `Remove photo ${index + 1}`, `移除第 ${index + 1} 张`)}
            onClick={() => onChange(images.filter((entry) => entry !== path))}
          >
            <X size={12} />
          </button>
        </li>
      ))}
      {images.length < MAX_PHOTOS && (
        <li className="pc-photo-add">
          <button type="button" onClick={onAdd}>
            <Plus size={16} />
            {l("Thêm ảnh", "Add", "添加")}
          </button>
        </li>
      )}
    </ul>
  );
}
