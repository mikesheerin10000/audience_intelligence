import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import CheckboxField from "./CheckboxField";

describe("CheckboxField", () => {
  it("toggles when the label text is clicked", () => {
    const handleChange = vi.fn();

    render(
      <CheckboxField checked={false} onChange={handleChange}>
        Enable digest emails
      </CheckboxField>,
    );

    fireEvent.click(screen.getByText("Enable digest emails"));

    expect(handleChange).toHaveBeenCalledTimes(1);
  });

  it("stops parent click handlers when propagation shielding is enabled", () => {
    const handleParentClick = vi.fn();

    render(
      <div onClick={handleParentClick}>
        <CheckboxField
          checked={false}
          onChange={() => {}}
          aria-label="Select alert 7"
          stopClickPropagation
        >
          Select
        </CheckboxField>
      </div>,
    );

    fireEvent.click(screen.getByRole("checkbox", { name: "Select alert 7" }));

    expect(handleParentClick).not.toHaveBeenCalled();
  });
});
