import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { App } from "./App";

describe("App Root Smoke Test", () => {
  it("renders application title, navigation bar, and skip link", () => {
    render(<App />);
    expect(screen.getByText("Skip to content")).toBeInTheDocument();
    expect(screen.getByText("AI Pull Request Reviewer")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Reviews" })).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Guidelines" }),
    ).toBeInTheDocument();
  });
});
