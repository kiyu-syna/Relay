import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { PlatformMarks } from "../../shared/components/Common";
import { PhotoStrip } from "./PhotoStrip";
import { addToDraft, MAX_PHOTOS, withImages } from "./utils";

describe("photo posts in the publish list", () => {
  it("keeps each video alone and puts pictures picked together into one post", () => {
    const items = addToDraft([], ["a.mp4", "1.jpg", "2.PNG", "b.mov"]);
    expect(items.map((item) => [item.file_path, item.image_paths?.length])).toEqual([
      ["a.mp4", undefined],
      ["b.mov", undefined],
      ["1.jpg", 2],
    ]);
    expect(addToDraft(items, ["2.PNG", "a.mp4"])).toEqual(items);
  });

  it("splits more pictures than one post takes", () => {
    const paths = Array.from({ length: MAX_PHOTOS + 1 }, (_, index) => `${index}.jpg`);
    expect(addToDraft([], paths).map((item) => item.image_paths?.length)).toEqual([MAX_PHOTOS, 1]);
  });

  it("follows the first picture and drops the post with its last one", () => {
    const [item] = addToDraft([], ["1.jpg", "2.jpg"]);
    expect(withImages(item, ["2.jpg", "1.jpg"])?.file_path).toBe("2.jpg");
    expect(withImages(item, [])).toBeNull();
  });

  it("reorders and removes pictures", () => {
    const onChange = vi.fn();
    render(<PhotoStrip images={["1.jpg", "2.jpg"]} onChange={onChange} onAdd={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Đưa ảnh 2 lên trước" }));
    expect(onChange).toHaveBeenLastCalledWith(["2.jpg", "1.jpg"]);
    fireEvent.click(screen.getByRole("button", { name: "Bỏ ảnh 1" }));
    expect(onChange).toHaveBeenLastCalledWith(["2.jpg"]);
  });
});

describe("deleting a published post", () => {
  const link = { status: "success", post_url: "https://example.test/p" };

  it("offers delete where Relay can do it, and hides it once deleted", () => {
    const onRemove = vi.fn();
    const { rerender } = render(
      <PlatformMarks platforms={["facebook", "tiktok", "x", "youtube"]} results={{ facebook: link, tiktok: link, x: link, youtube: link }} onRemove={onRemove} />,
    );
    for (const name of ["TikTok", "X", "YouTube"]) expect(screen.getByRole("button", { name: `Xoá bài trên ${name}` })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Xoá bài trên Facebook" }));
    expect(onRemove).toHaveBeenCalledWith("facebook");
    rerender(
      <PlatformMarks platforms={["facebook"]} results={{ facebook: { ...link, removal: "removed" } }} onRemove={onRemove} />,
    );
    expect(screen.queryByRole("button", { name: "Xoá bài trên Facebook" })).toBeNull();
    expect(screen.getByRole("img", { name: "Đã xoá bài" })).toBeTruthy();
    rerender(
      <PlatformMarks platforms={["facebook"]} results={{ facebook: { ...link, removal: "removing" } }} onRemove={onRemove} />,
    );
    expect(screen.queryByRole("button", { name: "Xoá bài trên Facebook" })).toBeNull();
    expect(screen.getByRole("img", { name: "Đang xoá bài…" })).toBeTruthy();
  });
});
