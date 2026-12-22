import { useEffect, useState } from "react";
import { localVideoUrl } from "./LocalVideoThumb";

/** Seconds; YouTube shows an upright or square video up to this long as a Short, whatever was picked. */
export const SHORTS_MAX_SECONDS = 180;

export type VideoShape = { width: number; height: number; seconds: number };
/** What YouTube makes of a video: "ask" is a short landscape one, the only kind with something to choose. */
export type YoutubeFit = "shorts" | "regular" | "ask";

/** Same rule as youtube_type_for in services/publishing/youtube_shorts_converter.py, which decides at upload. */
export function youtubeFit({ width, height, seconds }: VideoShape): YoutubeFit {
  if (!width || !height) return "ask";
  if (seconds > SHORTS_MAX_SECONDS + 0.5) return "regular";
  return height >= width ? "shorts" : "ask";
}

const known = new Map<string, YoutubeFit>();

function readShape(url: string): Promise<VideoShape> {
  return new Promise((resolve, reject) => {
    const video = document.createElement("video");
    const finish = (done: () => void) => {
      window.clearTimeout(timer);
      video.onloadedmetadata = video.onerror = null;
      video.removeAttribute("src");
      video.load();
      done();
    };
    const timer = window.setTimeout(() => finish(() => reject(new Error("timeout"))), 8000);
    video.onloadedmetadata = () => {
      const shape = { width: video.videoWidth, height: video.videoHeight, seconds: video.duration || 0 };
      finish(() => resolve(shape));
    };
    video.onerror = () => finish(() => reject(new Error("unreadable")));
    video.preload = "metadata";
    video.src = url;
  });
}

/** The kinds found among ``paths``; null while still looking. A file that cannot be read counts as "ask". */
export function useYoutubeFits(paths: string[]): YoutubeFit[] | null {
  const key = paths.join("\n");
  const [found, setFound] = useState<{ key: string; fits: YoutubeFit[] } | null>(null);
  useEffect(() => {
    let alive = true;
    void (async () => {
      const fits = new Set<YoutubeFit>();
      // One at a time: a batch can hold a hundred videos.
      for (const path of key ? key.split("\n") : []) {
        let fit = known.get(path);
        if (!fit) {
          try {
            fit = youtubeFit(await readShape(await localVideoUrl(path)));
            known.set(path, fit);
          } catch {
            fit = "ask";
          }
        }
        if (!alive) return;
        fits.add(fit);
      }
      setFound({ key, fits: [...fits] });
    })();
    return () => {
      alive = false;
    };
  }, [key]);
  return found?.key === key ? found.fits : null;
}
