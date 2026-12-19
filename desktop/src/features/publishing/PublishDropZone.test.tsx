import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { PublishDropZone } from "./PublishDropZone";

vi.mock("../../shared/i18n", () => ({
  useI18n: () => ({ l: (_vi: string, en: string) => en }),
}));

function setup(props: Partial<Parameters<typeof PublishDropZone>[0]> = {}) {
  const handlers = { onPick: vi.fn(), onPhone: vi.fn(), onLink: vi.fn() };
  render(<PublishDropZone dragging={false} upload={null} {...handlers} {...props} />);
  return handlers;
}

describe("PublishDropZone", () => {
  it("opens the file picker when clicked or activated from the keyboard", () => {
    const { onPick } = setup();
    const zone = screen.getByRole("button", { name: /Drag videos here/ });
    fireEvent.click(zone);
    fireEvent.keyDown(zone, { key: "Enter" });
    fireEvent.keyDown(zone, { key: " " });
    fireEvent.keyDown(zone, { key: "a" });
    expect(onPick).toHaveBeenCalledTimes(3);
  });

  it("offers the phone and link ways of adding videos", () => {
    const { onPhone, onLink, onPick } = setup();
    fireEvent.click(screen.getByRole("button", { name: /from your phone/i }));
    fireEvent.click(screen.getByRole("button", { name: /from a link/i }));
    expect(onPhone).toHaveBeenCalledOnce();
    expect(onLink).toHaveBeenCalledOnce();
    expect(onPick).not.toHaveBeenCalled();
  });

  it("asks to drop while files are dragged over", () => {
    setup({ dragging: true });
    expect(screen.getByText("Drop to add the videos")).toBeInTheDocument();
  });

  it("shows which video is being received and does not open the picker meanwhile", () => {
    const { onPick } = setup({ upload: { total: 3, done: 1, fraction: 0.5, name: "second.mp4" } });
    expect(screen.getByText(/Receiving videos 2\/3/)).toBeInTheDocument();
    expect(screen.getByText("second.mp4")).toBeInTheDocument();
    const zone = screen.getByRole("button", { name: /Receiving videos/ });
    expect(zone).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(zone);
    fireEvent.keyDown(zone, { key: "Enter" });
    expect(onPick).not.toHaveBeenCalled();
  });
});
