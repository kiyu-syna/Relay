/** Videos the app can publish; the same ones the file picker offers. */
export const VIDEO_EXTENSIONS = ["mp4", "m4v", "mov", "webm"] as const;

/** Pictures that can be published as a photo post (Facebook, Instagram and Threads). */
export function isPhotoPath(name: string): boolean {
  return /\.(jpe?g|png)$/i.test(name);
}

export function isVideoFile(file: Pick<File, "name">): boolean {
  const dot = file.name.lastIndexOf(".");
  return dot > 0 && (VIDEO_EXTENSIONS as readonly string[]).includes(file.name.slice(dot + 1).toLowerCase());
}

function failure(request: XMLHttpRequest): string {
  try {
    const detail = (JSON.parse(request.responseText) as { detail?: unknown }).detail;
    if (typeof detail === "string" && detail) return detail;
  } catch {
    // Not a message from the app: say what is known.
  }
  return `HTTP ${request.status}`;
}

/**
 * Sends a video dropped on the page to the app and gives back the path it was kept at.
 * A page cannot see where a dropped file lives, so the file itself goes to the app (a request, not the bridge,
 * so that a large video is streamed from disk instead of being read into memory).
 */
export async function uploadLocalVideo(file: File, onProgress?: (fraction: number) => void): Promise<string> {
  const address = await window.dyna?.localUploadUrl?.();
  if (!address) throw new Error("no-bridge");
  const url = new URL(address);
  url.searchParams.set("name", file.name);
  return new Promise<string>((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", url.toString());
    request.setRequestHeader("Content-Type", "application/octet-stream");
    request.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) onProgress?.(event.loaded / event.total);
    };
    request.onerror = () => reject(new Error("Không kết nối được với Relay."));
    request.onabort = () => reject(new Error("Đã hủy."));
    request.onload = () => {
      if (request.status < 200 || request.status >= 300) return reject(new Error(failure(request)));
      try {
        const path = (JSON.parse(request.responseText) as { path?: unknown }).path;
        if (typeof path === "string" && path) return resolve(path);
      } catch {
        // Falls through to the error below.
      }
      reject(new Error("Relay không trả về đường dẫn file."));
    };
    request.send(file);
  });
}

export const COVER_EXTENSIONS = ["jpg", "jpeg", "png", "webp"] as const;

export function isCoverFile(file: Pick<File, "name">): boolean {
  const dot = file.name.lastIndexOf(".");
  return dot > 0 && (COVER_EXTENSIONS as readonly string[]).includes(file.name.slice(dot + 1).toLowerCase());
}

/** Sends a cover image dropped on the page to the app and gives back the path it was kept at. */
export async function uploadLocalCover(file: File): Promise<string> {
  const address = await window.dyna?.localUploadUrl?.();
  if (!address) throw new Error("no-bridge");
  const url = new URL(address);
  url.pathname = "/api/local-media/upload-cover";
  url.searchParams.set("name", file.name);
  return new Promise<string>((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", url.toString());
    request.setRequestHeader("Content-Type", "application/octet-stream");
    request.onerror = () => reject(new Error("Không kết nối được với Relay."));
    request.onload = () => {
      if (request.status < 200 || request.status >= 300) return reject(new Error(failure(request)));
      try {
        const path = (JSON.parse(request.responseText) as { path?: unknown }).path;
        if (typeof path === "string" && path) return resolve(path);
      } catch {
        // Falls through to the error below.
      }
      reject(new Error("Relay không trả về đường dẫn ảnh."));
    };
    request.send(file);
  });
}
