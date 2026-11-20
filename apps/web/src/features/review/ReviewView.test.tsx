import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import type { ReviewView as ReviewViewType } from "../../api/types";
import { renderWithProviders } from "../../test/renderWithProviders";
import { ReviewView } from "./ReviewView";

describe("ReviewView Component Tests", () => {
  const mockReview: ReviewViewType = {
    id: "rev-test-123",
    title: "Security Hardening PR",
    source_type: "local_diff",
    status: "awaiting_approval",
    raw_diff_hash: "hash-abc",
    risk_score: "critical",
    created_at: "2026-11-20T10:00:00Z",
    summary: {
      overall_risk: "critical",
      score: 55,
      executive_summary:
        "Major security issues detected in authentication and authorization flows.",
      key_recommendations: [
        "Sanitize SQL query parameters",
        "Store secrets in environment variables",
      ],
      category_breakdown: {
        security: 1,
        correctness: 1,
      },
    },
    findings: [
      {
        id: "f-sec",
        review_id: "rev-test-123",
        category: "security",
        severity: "critical",
        file_path: "src/db.py",
        line_start: 25,
        line_end: 28,
        title: "SQL Injection Vulnerability",
        description: "Raw string concatenation detected in query.",
        suggestion: "Use parameterized queries.",
        code_snippet: 'query = "SELECT * FROM users WHERE id = " + user_id',
        confidence_score: 0.98,
        status: "open",
        dedupe_fingerprint: "fp-sec",
      },
      {
        id: "f-corr",
        review_id: "rev-test-123",
        category: "correctness",
        severity: "medium",
        file_path: "src/math_utils.py",
        line_start: 5,
        line_end: 6,
        title: "Off-by-one in index range",
        description: "Index check is <= length instead of < length.",
        confidence_score: 0.85,
        status: "open",
        dedupe_fingerprint: "fp-corr",
      },
    ],
  };

  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, "getReview").mockResolvedValue(mockReview);
  });

  it("renders review details, executive summary, and findings", async () => {
    renderWithProviders(
      <Routes>
        <Route path="/reviews/:id" element={<ReviewView />} />
      </Routes>,
      {
        initialEntries: ["/reviews/rev-test-123"],
      },
    );

    expect(
      await screen.findByText("Security Hardening PR"),
    ).toBeInTheDocument();
    expect(screen.getByText("Score:")).toBeInTheDocument();
    expect(screen.getByText("55/100")).toBeInTheDocument();
    expect(
      screen.getByText(/Major security issues detected in authentication/),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Sanitize SQL query parameters"),
    ).toBeInTheDocument();

    // Both findings rendered
    expect(screen.getByText("SQL Injection Vulnerability")).toBeInTheDocument();
    expect(screen.getByText("Off-by-one in index range")).toBeInTheDocument();
  });

  it("filters findings by severity dropdown", async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <Routes>
        <Route path="/reviews/:id" element={<ReviewView />} />
      </Routes>,
      {
        initialEntries: ["/reviews/rev-test-123"],
      },
    );

    expect(
      await screen.findByText("SQL Injection Vulnerability"),
    ).toBeInTheDocument();
    expect(screen.getByText("Off-by-one in index range")).toBeInTheDocument();

    const severitySelect = screen.getByLabelText("Filter by Severity");
    await user.selectOptions(severitySelect, "critical");

    expect(screen.getByText("SQL Injection Vulnerability")).toBeInTheDocument();
    expect(
      screen.queryByText("Off-by-one in index range"),
    ).not.toBeInTheDocument();
  });

  it("switches between Findings tab and Unified Diff View tab", async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <Routes>
        <Route path="/reviews/:id" element={<ReviewView />} />
      </Routes>,
      {
        initialEntries: ["/reviews/rev-test-123"],
      },
    );

    const diffTab = await screen.findByRole("tab", {
      name: /Unified Diff View/i,
    });
    await user.click(diffTab);

    expect(screen.getByText("src/db.py")).toBeInTheDocument();
    expect(screen.getByText("src/math_utils.py")).toBeInTheDocument();
  });
});
