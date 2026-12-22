import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import FirstCommentCard, { firstCommentLength } from "./FirstCommentCard";
import type { ProfileConfig } from "../../shared/types";

const l = (vi: string) => vi;

function setup(first_comment?: ProfileConfig["first_comment"]) {
  const update = vi.fn();
  const profile = { id: "5", name: "Jett", enabled: true, youtube: { enabled: true }, first_comment } as unknown as ProfileConfig;
  render(<FirstCommentCard profile={profile} update={update} l={l} />);
  return update;
}

describe("FirstCommentCard", () => {
  it("is folded while off and turns on with the default platforms", () => {
    const update = setup();
    expect(screen.queryByText("Bình luận trên")).toBeNull();
    fireEvent.click(screen.getByLabelText("Bật bình luận đầu tiên"));
    expect(update).toHaveBeenCalledWith({
      first_comment: { enabled: true, platforms: ["youtube", "facebook", "instagram", "x", "threads"], delay_minutes: 2, texts: [] },
    });
  });

  it("offers no TikTok and saves only filled texts", () => {
    const update = setup({ enabled: true, texts: ["Link 1"], platforms: ["youtube"], delay_minutes: 5 });
    expect(screen.queryByRole("button", { name: /TikTok/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Thêm mẫu/ }));
    fireEvent.change(screen.getByLabelText("Mẫu bình luận 2"), { target: { value: "Link 2 https://s.shopee.vn/x" } });
    expect(update).toHaveBeenLastCalledWith({
      first_comment: { enabled: true, platforms: ["youtube"], delay_minutes: 5, texts: ["Link 1", "Link 2 https://s.shopee.vn/x"] },
    });
    fireEvent.click(screen.getByRole("button", { name: /^X chưa bật đăng$/ }));
    expect(update).toHaveBeenLastCalledWith(expect.objectContaining({ first_comment: expect.objectContaining({ platforms: ["youtube", "x"] }) }));
  });

  it("warns which platform a text is too long for", () => {
    setup({ enabled: true, texts: ["a".repeat(290)], platforms: ["youtube", "x"], delay_minutes: 2 });
    expect(screen.getByText(/Quá dài cho/)).toHaveTextContent("X (290/280)");
    expect(screen.getByText(/Quá dài cho/)).not.toHaveTextContent("YouTube");
  });

  it("counts a link as 23 on X", () => {
    expect(firstCommentLength("Mua: https://s.shopee.vn/very-long-link-indeed-1234567890", "x")).toBe(5 + 23);
    expect(firstCommentLength("Mua: https://s.shopee.vn/abc", "youtube")).toBe(28);
  });
});
