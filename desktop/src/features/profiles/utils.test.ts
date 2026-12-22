import { describe, expect, it } from "vitest";
import {
  detectSourcePlatform,
  normalizeTikTokUsername,
  sourceFromInput,
  sourceIdentity,
  sourceInputValue,
  tiktokInputValue,
} from "./utils";

describe("profile source utilities", () => {
  it("normalizes TikTok handles and profile URLs", () => {
    expect(normalizeTikTokUsername("@creator")).toBe("creator");
    expect(normalizeTikTokUsername("https://www.tiktok.com/@creator/video/123")).toBe("creator");
  });

  it("creates stable source identities", () => {
    expect(sourceIdentity({ platform: "tiktok", unique_id: "@Creator" })).toBe("tiktok:creator");
    expect(sourceIdentity({ platform: "douyin", sec_uid: "MS4wLjAB" })).toBe("douyin:ms4wljab");
    expect(sourceIdentity({ platform: "youtube", unique_id: "https://youtube.com/@MrBeast/shorts" })).toBe(
      "youtube:@mrbeast",
    );
  });

  it("formats TikTok input with one @ prefix", () => {
    expect(tiktokInputValue({ platform: "tiktok", unique_id: "creator" })).toBe("@creator");
    expect(tiktokInputValue({ platform: "tiktok", unique_id: "@creator" })).toBe("@creator");
  });

  it("reads the platform from a pasted channel link", () => {
    expect(detectSourcePlatform("https://www.youtube.com/@MrBeast")).toBe("youtube");
    expect(detectSourcePlatform("youtube.com/channel/UCX6OQ3DkcsbYNE6H8uQQuVA")).toBe("youtube");
    expect(detectSourcePlatform("UCX6OQ3DkcsbYNE6H8uQQuVA")).toBe("youtube");
    expect(detectSourcePlatform("https://www.facebook.com/MrBeast6000/reels/")).toBe("facebook");
    expect(detectSourcePlatform("instagram.com/natgeo/")).toBe("instagram");
    expect(detectSourcePlatform("https://www.douyin.com/user/MS4wLjABAAAA")).toBe("douyin");
    expect(detectSourcePlatform("@creator")).toBe("");
  });

  it("turns a pasted line into the channel it names", () => {
    expect(sourceFromInput("https://www.youtube.com/@MrBeast/shorts", "tiktok")).toMatchObject({
      platform: "youtube",
      unique_id: "@MrBeast",
    });
    expect(sourceFromInput("https://www.facebook.com/profile.php?id=10008&sk=reels_tab", "tiktok")).toMatchObject({
      platform: "facebook",
      unique_id: "10008",
    });
    expect(sourceFromInput("@natgeo", "instagram")).toMatchObject({ platform: "instagram", unique_id: "natgeo" });
    expect(sourceFromInput("https://www.douyin.com/user/MS4wLjABAAAA?from=x", "tiktok")).toMatchObject({
      platform: "douyin",
      sec_uid: "MS4wLjABAAAA",
    });
    // A link to one video names no channel.
    expect(sourceFromInput("https://www.instagram.com/reel/DhKqTTSPAg8/", "tiktok")).toBeNull();
    expect(sourceFromInput("https://www.facebook.com/reel/123", "tiktok")).toBeNull();
  });

  it("shows each account the way people write it", () => {
    expect(sourceInputValue({ platform: "instagram", unique_id: "natgeo" })).toBe("@natgeo");
    expect(sourceInputValue({ platform: "youtube", unique_id: "@MrBeast" })).toBe("@MrBeast");
    expect(sourceInputValue({ platform: "facebook", unique_id: "MrBeast6000" })).toBe("MrBeast6000");
    expect(sourceIdentity({ platform: "youtube", unique_id: "user/OldName" })).toBe("youtube:user/oldname");
  });
});
