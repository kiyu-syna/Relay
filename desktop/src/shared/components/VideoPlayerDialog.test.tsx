import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Job } from "../types";
import { VideoPlayerDialog } from "./JobCells";

vi.mock("../i18n", () => ({ useI18n: () => ({ l: (_vi: string, en: string) => en }) }));

async function findVideo() {
  return waitFor(() => {
    const video = document.querySelector("video");
    if (!video) throw new Error("video not rendered yet");
    return video as HTMLVideoElement;
  });
}

const job = { profile_id: "1", video_id: "9", status: "scheduled", media_available: true } as Job;

describe("VideoPlayerDialog", () => {
  beforeEach(() => {
    (window as unknown as { dyna: unknown }).dyna = {
      jobMediaUrl: vi.fn().mockResolvedValue("http://127.0.0.1/video"),
    };
  });
  afterEach(() => {
    delete (window as unknown as { dyna?: unknown }).dyna;
  });

  it("takes the shape of the video once its size is known", async () => {
    render(<VideoPlayerDialog job={job} onClose={vi.fn()} onOpenLink={vi.fn()} />);
    const video = await findVideo();
    const dialog = screen.getByRole("dialog");
    expect(dialog.style.width).toContain("1.7777");

    Object.defineProperty(video, "videoWidth", { value: 1080 });
    Object.defineProperty(video, "videoHeight", { value: 1920 });
    act(() => {
      fireEvent.loadedMetadata(video);
    });

    expect(dialog.style.width).toContain("0.5625");
    expect(video.style.aspectRatio).toBe("0.5625");
  });

  it("keeps the default shape when the size is unknown", async () => {
    render(<VideoPlayerDialog job={job} onClose={vi.fn()} onOpenLink={vi.fn()} />);
    const video = await findVideo();

    act(() => {
      fireEvent.loadedMetadata(video);
    });

    expect(screen.getByRole("dialog").style.width).toContain("1.7777");
  });
});
