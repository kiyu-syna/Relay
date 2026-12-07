import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useFileDrop } from "./useFileDrop";

function Target({ onFiles }: { onFiles(files: File[]): void }) {
  const { dragging, handlers } = useFileDrop(onFiles);
  return (
    <div data-testid="zone" data-dragging={String(dragging)} {...handlers}>
      <span data-testid="child">child</span>
    </div>
  );
}

const file = new File(["x"], "a.mp4", { type: "video/mp4" });
const files = { types: ["Files"], files: [file], dropEffect: "none" };
const card = { types: ["text/plain"], files: [], dropEffect: "none" };

describe("useFileDrop", () => {
  it("lights up while files are dragged over and clears when they leave", () => {
    render(<Target onFiles={vi.fn()} />);
    const zone = screen.getByTestId("zone");
    fireEvent.dragEnter(zone, { dataTransfer: files });
    expect(zone.dataset.dragging).toBe("true");
    fireEvent.dragLeave(zone, { dataTransfer: files });
    expect(zone.dataset.dragging).toBe("false");
  });

  it("stays lit while the pointer moves between the children", () => {
    render(<Target onFiles={vi.fn()} />);
    const zone = screen.getByTestId("zone");
    fireEvent.dragEnter(zone, { dataTransfer: files });
    fireEvent.dragEnter(screen.getByTestId("child"), { dataTransfer: files });
    fireEvent.dragLeave(zone, { dataTransfer: files });
    expect(zone.dataset.dragging).toBe("true");
    fireEvent.dragLeave(screen.getByTestId("child"), { dataTransfer: files });
    expect(zone.dataset.dragging).toBe("false");
  });

  it("hands over the dropped files and stops being lit", () => {
    const onFiles = vi.fn();
    render(<Target onFiles={onFiles} />);
    const zone = screen.getByTestId("zone");
    fireEvent.dragEnter(zone, { dataTransfer: files });
    fireEvent.drop(zone, { dataTransfer: files });
    expect(onFiles).toHaveBeenCalledWith([file]);
    expect(zone.dataset.dragging).toBe("false");
  });

  it("allows the drop by cancelling the dragover", () => {
    render(<Target onFiles={vi.fn()} />);
    const notCancelled = fireEvent.dragOver(screen.getByTestId("zone"), { dataTransfer: files });
    expect(notCancelled).toBe(false);
  });

  it("ignores drags that carry no files, such as the app's own cards", () => {
    const onFiles = vi.fn();
    render(<Target onFiles={onFiles} />);
    const zone = screen.getByTestId("zone");
    fireEvent.dragEnter(zone, { dataTransfer: card });
    expect(zone.dataset.dragging).toBe("false");
    expect(fireEvent.dragOver(zone, { dataTransfer: card })).toBe(true);
    fireEvent.drop(zone, { dataTransfer: card });
    expect(onFiles).not.toHaveBeenCalled();
  });
});
