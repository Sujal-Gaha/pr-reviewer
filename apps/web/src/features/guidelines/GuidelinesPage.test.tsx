import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import type { GuidelineView } from "../../api/types";
import { renderWithProviders } from "../../test/renderWithProviders";
import { GuidelinesPage } from "./GuidelinesPage";

describe("GuidelinesPage Feature Tests", () => {
  const mockGuidelines: GuidelineView[] = [
    {
      id: "g-sec-1",
      title: "Python SQL Safety Rules",
      category: "security",
      content: "## Rule: Parameterized Queries\nAlways use params.",
      chunk_count: 2,
      created_at: "2026-11-20T09:00:00Z",
    },
  ];

  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, "listGuidelines").mockResolvedValue(mockGuidelines);
  });

  it("renders registered guidelines with chunk counts and categories", async () => {
    renderWithProviders(<GuidelinesPage />);

    expect(
      await screen.findByText("Python SQL Safety Rules"),
    ).toBeInTheDocument();
    expect(screen.getByText("security")).toBeInTheDocument();
    expect(screen.getByText("2 Rule Chunks")).toBeInTheDocument();
  });

  it("opens inspect modal and displays guideline markdown content", async () => {
    const user = userEvent.setup();
    renderWithProviders(<GuidelinesPage />);

    const inspectBtn = await screen.findByRole("button", {
      name: /Inspect Chunks/i,
    });
    await user.click(inspectBtn);

    expect(screen.getByText(/Always use params\./)).toBeInTheDocument();

    const closeBtn = screen.getByRole("button", { name: "Close" });
    await user.click(closeBtn);
  });

  it("creates new guideline and refreshes list", async () => {
    const user = userEvent.setup();
    const createSpy = vi.spyOn(api, "createGuideline").mockResolvedValueOnce({
      id: "g-new-1",
      title: "PEP8 Naming Conventions",
      category: "maintainability",
      content: "## Rule: Snake Case Functions",
      chunk_count: 1,
    });

    renderWithProviders(<GuidelinesPage />);

    const addBtn = await screen.findByRole("button", {
      name: /Add Guideline/i,
    });
    await user.click(addBtn);

    const titleInput = screen.getByLabelText(/Document \/ Standard Title/i);
    fireEvent.change(titleInput, {
      target: { value: "PEP8 Naming Conventions" },
    });

    const contentInput = screen.getByLabelText(/Markdown Rules Content/i);
    fireEvent.change(contentInput, {
      target: { value: "## Rule: Snake Case Functions" },
    });

    const submitBtn = screen.getByRole("button", { name: /Ingest & Index/i });
    await user.click(submitBtn);

    await waitFor(() => {
      expect(createSpy).toHaveBeenCalledWith({
        title: "PEP8 Naming Conventions",
        category: "maintainability",
        content: "## Rule: Snake Case Functions",
      });
    });
  });

  it("deletes guideline with confirmation dialog", async () => {
    const user = userEvent.setup();
    const deleteSpy = vi.spyOn(api, "deleteGuideline").mockResolvedValueOnce();

    renderWithProviders(<GuidelinesPage />);

    const deleteBtn = await screen.findByRole("button", { name: "Delete" });
    await user.click(deleteBtn);

    expect(screen.getByText("Delete Coding Standard")).toBeInTheDocument();

    const confirmBtn = screen.getByRole("button", { name: "Confirm Delete" });
    await user.click(confirmBtn);

    await waitFor(() => {
      expect(deleteSpy).toHaveBeenCalledWith("g-sec-1");
    });
  });
});
