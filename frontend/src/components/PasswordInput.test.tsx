import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import PasswordInput from "./PasswordInput";

describe("PasswordInput", () => {
  it("renders as a password field by default", () => {
    render(<PasswordInput value="" onChange={() => {}} />);
    const input = document.querySelector("input") as HTMLInputElement;
    expect(input).toBeTruthy();
    expect(input.type).toBe("password");
  });

  it("toggles to text on Show click and back on Hide", () => {
    render(<PasswordInput value="secret" onChange={() => {}} />);
    const toggle = screen.getByRole("button", { name: "Show password" });
    const input = document.querySelector("input") as HTMLInputElement;

    fireEvent.click(toggle);
    expect(input.type).toBe("text");
    expect(screen.getByRole("button", { name: "Hide password" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Hide password" }));
    expect(input.type).toBe("password");
  });

  it("calls onChange with the input value", () => {
    const onChange = vi.fn();
    render(<PasswordInput value="" onChange={onChange} />);
    const input = document.querySelector("input") as HTMLInputElement;

    fireEvent.change(input, { target: { value: "typed" } });
    expect(onChange).toHaveBeenCalledWith("typed");
  });

  it("disables autocapitalize, autocorrect, and spellcheck", () => {
    render(<PasswordInput value="" onChange={() => {}} />);
    const input = document.querySelector("input") as HTMLInputElement;

    expect(input.getAttribute("autocapitalize")).toBe("none");
    expect(input.getAttribute("autocorrect")).toBe("off");
    expect(input.getAttribute("spellcheck")).toBe("false");
  });
});
