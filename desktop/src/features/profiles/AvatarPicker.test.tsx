import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import AvatarPicker from "./AvatarPicker";

vi.mock("../../shared/i18n", () => ({
  useI18n: () => ({ l: (_vi: string, en: string) => en }),
}));

describe("AvatarPicker", () => {
  it("shows the Profile id until a picture is chosen", () => {
    render(<AvatarPicker id="3" onChange={vi.fn()} />);

    expect(screen.getByText("3")).toBeInTheDocument();
    expect(screen.getByTitle("Choose a Profile picture")).toBeInTheDocument();
    expect(screen.queryByLabelText("Remove the picture")).toBeNull();
  });

  it("shows the picture and lets it be removed", () => {
    const onChange = vi.fn();
    const { container } = render(<AvatarPicker id="3" avatar="data:image/jpeg;base64,AAAA" onChange={onChange} />);

    expect(container.querySelector("img")).toHaveAttribute("src", "data:image/jpeg;base64,AAAA");
    fireEvent.click(screen.getByLabelText("Remove the picture"));

    expect(onChange).toHaveBeenCalledWith("");
  });
});
