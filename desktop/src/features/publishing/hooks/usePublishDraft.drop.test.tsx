import { act, renderHook } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { uploadLocalVideo } from "../ingest/uploadLocalFile";
import { usePublishDraft } from "./usePublishDraft";

vi.mock("../ingest/uploadLocalFile", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../ingest/uploadLocalFile")>()),
  uploadLocalVideo: vi.fn(),
}));

const uploadMock = vi.mocked(uploadLocalVideo);
const originalBridge = window.dyna;
const l = (_vi: string, en: string) => en;
const video = (name: string) => new File(["x"], name, { type: "video/mp4" });

function mount() {
  return renderHook(() => {
    const [message, setMessage] = useState("");
    const [error, setError] = useState("");
    const draft = usePublishDraft({ l, setMessage, setError });
    return { ...draft, message, error };
  });
}

describe("usePublishDraft dropped videos", () => {
  beforeEach(() => {
    uploadMock.mockReset();
    uploadMock.mockImplementation(async (file) => `C:/relay/dropped/${file.name}`);
    Object.defineProperty(window, "dyna", {
      configurable: true,
      value: { localUploadUrl: vi.fn().mockResolvedValue("http://127.0.0.1:1/upload") },
    });
  });

  afterEach(() => {
    Object.defineProperty(window, "dyna", { configurable: true, value: originalBridge });
  });

  it("adds each dropped video under the path the app stored it at", async () => {
    const { result } = mount();
    await act(async () => result.current.addDroppedFiles([video("a.mp4"), video("b.mov")]));
    expect(result.current.items.map((item) => item.file_path)).toEqual([
      "C:/relay/dropped/a.mp4",
      "C:/relay/dropped/b.mov",
    ]);
    expect(result.current.error).toBe("");
    expect(result.current.upload).toBeNull();
  });

  it("keeps going when one video fails and says which", async () => {
    uploadMock.mockImplementation(async (file) => {
      if (file.name === "bad.mp4") throw new Error("Video quá lớn");
      return `C:/relay/dropped/${file.name}`;
    });
    const { result } = mount();
    await act(async () => result.current.addDroppedFiles([video("bad.mp4"), video("good.mp4")]));
    expect(result.current.items.map((item) => item.file_path)).toEqual(["C:/relay/dropped/good.mp4"]);
    expect(result.current.error).toContain("bad.mp4");
    expect(result.current.error).toContain("Video quá lớn");
  });

  it("skips what is not a video and tells how many", async () => {
    const { result } = mount();
    await act(async () => result.current.addDroppedFiles([video("a.mp4"), video("notes.txt")]));
    expect(uploadMock).toHaveBeenCalledTimes(1);
    expect(result.current.items).toHaveLength(1);
    expect(result.current.error).toMatch(/1 /);
  });

  it("refuses a drop with no video in it without uploading", async () => {
    const { result } = mount();
    await act(async () => result.current.addDroppedFiles([video("notes.txt")]));
    expect(uploadMock).not.toHaveBeenCalled();
    expect(result.current.items).toHaveLength(0);
    expect(result.current.error).not.toBe("");
  });

  it("explains that dropping needs the desktop app when the bridge is missing", async () => {
    Object.defineProperty(window, "dyna", { configurable: true, value: undefined });
    const { result } = mount();
    await act(async () => result.current.addDroppedFiles([video("a.mp4")]));
    expect(uploadMock).not.toHaveBeenCalled();
    expect(result.current.error).toContain("Relay Desktop");
  });

  it("ignores a second drop while the first is still being received", async () => {
    let finish: (path: string) => void = () => undefined;
    uploadMock.mockImplementationOnce(() => new Promise<string>((resolve) => (finish = resolve)));
    const { result } = mount();
    let first: Promise<void> = Promise.resolve();
    act(() => {
      first = result.current.addDroppedFiles([video("a.mp4")]);
    });
    expect(result.current.upload).toMatchObject({ total: 1, done: 0, name: "a.mp4" });
    await act(async () => result.current.addDroppedFiles([video("b.mp4")]));
    expect(uploadMock).toHaveBeenCalledTimes(1);
    await act(async () => {
      finish("C:/relay/dropped/a.mp4");
      await first;
    });
    expect(result.current.items.map((item) => item.file_path)).toEqual(["C:/relay/dropped/a.mp4"]);
  });

  it("clears the previous message when something new is dropped", async () => {
    const { result } = mount();
    await act(async () => result.current.addDroppedFiles([video("notes.txt")]));
    expect(result.current.error).not.toBe("");
    await act(async () => result.current.addDroppedFiles([video("a.mp4")]));
    expect(result.current.error).toBe("");
  });
});
