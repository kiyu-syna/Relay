import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { PublisherProfile } from "../../shared/types";
import { TargetPicker } from "./TargetPicker";
import { youtubeFit, type YoutubeFit } from "./youtubeFit";

vi.mock("../../shared/i18n", () => ({ useI18n: () => ({ locale: "vi", l: (vi: string) => vi }) }));

describe("youtubeFit", () => {
  it("asks only about a short landscape video", () => {
    expect(youtubeFit({ width: 1080, height: 1920, seconds: 30 })).toBe("shorts");
    expect(youtubeFit({ width: 1080, height: 1080, seconds: 180 })).toBe("shorts");
    expect(youtubeFit({ width: 1080, height: 1920, seconds: 200 })).toBe("regular");
    expect(youtubeFit({ width: 1920, height: 1080, seconds: 600 })).toBe("regular");
    expect(youtubeFit({ width: 1920, height: 1080, seconds: 30 })).toBe("ask");
    expect(youtubeFit({ width: 0, height: 0, seconds: 0 })).toBe("ask");
  });
});

describe("the YouTube choice in the picker", () => {
  const profile = {
    id: "5", name: "Jett", enabled: true, available: true, reason: "", youtube_video_type: "regular",
    platforms: { youtube: true },
  } as unknown as PublisherProfile;
  const show = (fits: YoutubeFit[] | null) => {
    const view = render(
      <TargetPicker
        profiles={{ data: { profiles: [profile] }, loading: false, error: "", refresh: vi.fn(), setData: vi.fn() }}
        targets={{ "5": ["youtube"] }}
        youtubeTypes={{}}
        youtubeFits={fits}
        setYoutubeType={vi.fn()}
        toggleProfile={vi.fn()}
        togglePlatform={vi.fn()}
      />,
    );
    const label = document.querySelector(".pc-picked-mode")?.textContent ?? "";
    fireEvent.click(screen.getByRole("button", { name: "Đổi hồ sơ" }));
    const asked = Boolean(screen.queryByRole("group", { name: "Video ngang trên YouTube của Jett" }));
    view.unmount();
    return { label, asked };
  };

  it("is hidden for upright videos, which are Shorts even when the profile says regular", () => {
    expect(show(["shorts"])).toEqual({ label: "YouTube Shorts", asked: false });
    expect(show(["regular"])).toEqual({ label: "YouTube thường", asked: false });
    expect(show(["shorts", "regular"])).toEqual({ label: "Shorts + YouTube thường", asked: false });
    expect(show(null)).toEqual({ label: "", asked: false });
  });

  it("is offered as soon as one video is landscape", () => {
    expect(show(["shorts", "ask"])).toEqual({ label: "Video ngang: YouTube thường", asked: true });
  });
});
