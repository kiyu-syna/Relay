import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { TargetMatrix } from "./TargetMatrix";

vi.mock("../../shared/i18n", () => ({ useI18n: () => ({ l: (_vi: string, en: string) => en }) }));

describe("TargetMatrix", () => {
  it("selects a profile from the card without hijacking platform clicks", () => {
    const toggleProfile = vi.fn();
    const togglePlatform = vi.fn();
    const profile = {
      id: "3",
      name: "SW",
      enabled: true,
      available: true,
      reason: "",
      platforms: { tiktok: false, youtube: true, facebook: false, x: false, instagram: false },
    };
    const { container } = render(
      <TargetMatrix
        profiles={{ data: { profiles: [profile] }, loading: false, error: "", refresh: vi.fn(), setData: vi.fn() }}
        targets={{ "3": ["youtube"] }}
        youtubeTypes={{}}
        setYoutubeType={vi.fn()}
        toggleProfile={toggleProfile}
        togglePlatform={togglePlatform}
      />,
    );

    fireEvent.click(container.querySelector(".pc-target")!);
    expect(toggleProfile).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole("checkbox", { name: "SW YouTube" }));
    expect(togglePlatform).toHaveBeenCalledWith(profile, "youtube");
    expect(toggleProfile).toHaveBeenCalledOnce();
  });

  it("selects an unselected profile when its platform label is clicked", () => {
    const toggleProfile = vi.fn();
    const profile = {
      id: "3",
      name: "SW",
      enabled: true,
      available: true,
      reason: "",
      platforms: { tiktok: false, youtube: true, facebook: false, x: false, instagram: false },
    };
    render(
      <TargetMatrix
        profiles={{ data: { profiles: [profile] }, loading: false, error: "", refresh: vi.fn(), setData: vi.fn() }}
        targets={{}}
        youtubeTypes={{}}
        setYoutubeType={vi.fn()}
        toggleProfile={toggleProfile}
        togglePlatform={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByText("YouTube"));
    expect(toggleProfile).toHaveBeenCalledWith(profile);
  });

  it("labels the YouTube choices clearly and records a regular upload", () => {
    const setYoutubeType = vi.fn();
    const profile = {
      id: "3",
      name: "SW",
      enabled: true,
      available: true,
      reason: "",
      youtube_video_type: "shorts" as const,
      platforms: { tiktok: false, youtube: true, facebook: false, x: false, instagram: false },
    };
    render(
      <TargetMatrix
        profiles={{ data: { profiles: [profile] }, loading: false, error: "", refresh: vi.fn(), setData: vi.fn() }}
        targets={{ "3": ["youtube"] }}
        youtubeTypes={{}}
        setYoutubeType={setYoutubeType}
        toggleProfile={vi.fn()}
        togglePlatform={vi.fn()}
      />,
    );

    expect(screen.getByRole("button", { name: "Turn into Shorts" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    fireEvent.click(screen.getByRole("button", { name: "Keep landscape" }));
    expect(setYoutubeType).toHaveBeenCalledWith("3", "regular");
  });
});
