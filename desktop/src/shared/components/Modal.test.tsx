import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { Modal } from "./Common";

function Nested() {
  const [outer, setOuter] = useState(true);
  const [inner, setInner] = useState(true);
  return outer ? (
    <Modal title="Outer" onClose={() => setOuter(false)}>
      {inner && (
        <Modal title="Inner" onClose={() => setInner(false)}>
          inside
        </Modal>
      )}
    </Modal>
  ) : null;
}

describe("Modal", () => {
  it("closes only the dialog on top when Escape is pressed", () => {
    render(<Nested />);
    expect(screen.getByRole("dialog", { name: "Inner" })).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Inner" })).not.toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Outer" })).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Outer" })).not.toBeInTheDocument();
  });
});
