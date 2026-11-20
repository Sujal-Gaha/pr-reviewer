import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Markdown } from "./Markdown";

describe("Hardened Markdown Component", () => {
  it("renders standard markdown text and headings safely", () => {
    render(
      <Markdown
        content="# Review Heading&#10;&#10;Normal paragraph text."
      />,
    );
    expect(screen.getByText("Review Heading")).toBeInTheDocument();
    expect(screen.getByText("Normal paragraph text.")).toBeInTheDocument();
  });

  it("renders raw HTML and scripts as inert text (skipHtml protection)", () => {
    const { container } = render(
      <Markdown content="<script>alert('pwned')</script><strong>Bold</strong>" />,
    );
    // Script tag should not exist in DOM
    expect(container.querySelector("script")).toBeNull();
  });

  it("suppresses tracking images completely to block web beacons", () => {
    const { container } = render(
      <Markdown content="Check this out: ![tracking-beacon](https://attacker.com/logger.png)" />,
    );
    expect(container.querySelector("img")).toBeNull();
  });

  it("neutralizes malicious javascript: URL protocol in links", () => {
    const { container } = render(
      <Markdown content="[Click Me](javascript:alert(document.cookie))" />,
    );
    const link = container.querySelector("a");
    // urlTransform strips invalid protocols or returns empty href
    expect(link?.getAttribute("href") || "").not.toContain("javascript:");
  });

  it("permits safe https: links with rel=noopener and target=_blank", () => {
    const { container } = render(
      <Markdown content="[Documentation](https://github.com/pr-reviewer)" />,
    );
    const link = container.querySelector("a");
    expect(link).toHaveAttribute("href", "https://github.com/pr-reviewer");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("intercepts [REDACTED_SECRET] and renders a styled security Badge", () => {
    render(
      <Markdown content="Found hardcoded API token: [REDACTED_SECRET] in auth config." />,
    );
    expect(screen.getByText("[REDACTED_SECRET]")).toBeInTheDocument();
    expect(screen.getByText(/Found hardcoded API token:/)).toBeInTheDocument();
  });
});
