import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { isVideoFile, uploadLocalVideo } from "./uploadLocalFile";

class FakeRequest {
  static last: FakeRequest;
  method = "";
  url = "";
  headers: Record<string, string> = {};
  body: unknown;
  status = 0;
  responseText = "";
  upload: { onprogress?: (event: { lengthComputable: boolean; loaded: number; total: number }) => void } = {};
  onload?: () => void;
  onerror?: () => void;
  onabort?: () => void;
  constructor() {
    FakeRequest.last = this;
  }
  open(method: string, url: string) {
    this.method = method;
    this.url = url;
  }
  setRequestHeader(name: string, value: string) {
    this.headers[name] = value;
  }
  send(body: unknown) {
    this.body = body;
  }
  reply(status: number, body: unknown) {
    this.status = status;
    this.responseText = typeof body === "string" ? body : JSON.stringify(body);
    this.onload?.();
  }
}

const originalBridge = window.dyna;
const video = new File(["x"], "clip one.mp4", { type: "video/mp4" });

describe("isVideoFile", () => {
  it("accepts the videos the file picker offers, in any letter case", () => {
    for (const name of ["a.mp4", "b.M4V", "c.mov", "d.WebM", "my.clip.mp4"]) expect(isVideoFile({ name })).toBe(true);
  });

  it("refuses everything else", () => {
    for (const name of ["notes.txt", "a.mp4.exe", "mp4", ".mp4", "folder", "a."]) expect(isVideoFile({ name })).toBe(false);
  });
});

describe("uploadLocalVideo", () => {
  beforeEach(() => {
    vi.stubGlobal("XMLHttpRequest", FakeRequest);
    Object.defineProperty(window, "dyna", {
      configurable: true,
      value: { localUploadUrl: vi.fn().mockResolvedValue("http://127.0.0.1:5555/api/local-media/upload?access_token=t") },
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    Object.defineProperty(window, "dyna", { configurable: true, value: originalBridge });
  });

  async function started(onProgress?: (fraction: number) => void) {
    const result = uploadLocalVideo(video, onProgress);
    await vi.waitFor(() => expect(FakeRequest.last?.body).toBe(video));
    return result;
  }

  it("posts the file itself under its own name and gives back the stored path", async () => {
    const promise = started();
    await vi.waitFor(() => expect(FakeRequest.last.body).toBe(video));
    const request = FakeRequest.last;
    const url = new URL(request.url);
    expect(request.method).toBe("POST");
    expect(url.searchParams.get("name")).toBe("clip one.mp4");
    expect(url.searchParams.get("access_token")).toBe("t");
    expect(request.headers["Content-Type"]).toBe("application/octet-stream");
    request.reply(200, { path: "C:/relay/dropped/clip one.mp4" });
    await expect(promise).resolves.toBe("C:/relay/dropped/clip one.mp4");
  });

  it("reports how much has been sent", async () => {
    const seen: number[] = [];
    const promise = started((fraction) => seen.push(fraction));
    await vi.waitFor(() => expect(FakeRequest.last.body).toBe(video));
    FakeRequest.last.upload.onprogress?.({ lengthComputable: true, loaded: 25, total: 100 });
    FakeRequest.last.upload.onprogress?.({ lengthComputable: false, loaded: 50, total: 0 });
    FakeRequest.last.reply(200, { path: "p" });
    await promise;
    expect(seen).toEqual([0.25]);
  });

  it("shows the app's own reason when the upload is refused", async () => {
    const promise = started();
    const failure = expect(promise).rejects.toThrow("Video quá lớn");
    await vi.waitFor(() => expect(FakeRequest.last.body).toBe(video));
    FakeRequest.last.reply(413, { detail: "Video quá lớn" });
    await failure;
  });

  it("falls back to the status when the answer is not from the app", async () => {
    const promise = started();
    const failure = expect(promise).rejects.toThrow("HTTP 502");
    await vi.waitFor(() => expect(FakeRequest.last.body).toBe(video));
    FakeRequest.last.reply(502, "<html>bad gateway</html>");
    await failure;
  });

  it("fails when the app answers without a path", async () => {
    const promise = started();
    const failure = expect(promise).rejects.toThrow();
    await vi.waitFor(() => expect(FakeRequest.last.body).toBe(video));
    FakeRequest.last.reply(200, {});
    await failure;
  });

  it("fails before sending anything outside the desktop app", async () => {
    Object.defineProperty(window, "dyna", { configurable: true, value: undefined });
    await expect(uploadLocalVideo(video)).rejects.toThrow("no-bridge");
  });
});
