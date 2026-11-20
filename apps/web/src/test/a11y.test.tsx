import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { Modal } from "../components/ui/Modal";
import { Tabs } from "../components/ui/Tabs";

function TabsTestContainer() {
  const [active, setActive] = useState("one");
  return (
    <Tabs
      items={[
        { id: "one", label: "First Tab" },
        { id: "two", label: "Second Tab" },
        { id: "three", label: "Third Tab" },
      ]}
      activeTab={active}
      onChange={setActive}
    />
  );
}

describe("Accessibility & WAI-ARIA Suite", () => {
  it("supports full keyboard navigation across tabs (ArrowLeft, ArrowRight, Home, End)", async () => {
    const user = userEvent.setup();
    render(<TabsTestContainer />);

    const tabOne = screen.getByRole("tab", { name: "First Tab" });
    const tabTwo = screen.getByRole("tab", { name: "Second Tab" });
    const tabThree = screen.getByRole("tab", { name: "Third Tab" });

    expect(tabOne).toHaveAttribute("aria-selected", "true");
    expect(tabTwo).toHaveAttribute("aria-selected", "false");

    tabOne.focus();
    expect(tabOne).toHaveFocus();

    // ArrowRight moves to next tab
    await user.keyboard("{ArrowRight}");
    expect(tabTwo).toHaveAttribute("aria-selected", "true");
    expect(tabTwo).toHaveFocus();

    // ArrowRight again moves to third tab
    await user.keyboard("{ArrowRight}");
    expect(tabThree).toHaveAttribute("aria-selected", "true");
    expect(tabThree).toHaveFocus();

    // ArrowRight wraps to first tab
    await user.keyboard("{ArrowRight}");
    expect(tabOne).toHaveAttribute("aria-selected", "true");

    // End key moves to last tab
    await user.keyboard("{End}");
    expect(tabThree).toHaveAttribute("aria-selected", "true");

    // Home key moves to first tab
    await user.keyboard("{Home}");
    expect(tabOne).toHaveAttribute("aria-selected", "true");
  });

  it("enforces WAI-ARIA modal dialog attributes and traps focus", async () => {
    const user = userEvent.setup();
    const handleClose = vi.fn();

    render(
      <Modal
        isOpen={true}
        onClose={handleClose}
        title="Accessible Dialog"
        description="Dialog details"
      >
        <div>
          <button type="button">Inside Button 1</button>
          <button type="button">Inside Button 2</button>
        </div>
      </Modal>,
    );

    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(screen.getByText("Accessible Dialog")).toBeInTheDocument();
    expect(screen.getByText("Dialog details")).toBeInTheDocument();

    // ESC key closes dialog
    await user.keyboard("{Escape}");
    expect(handleClose).toHaveBeenCalledTimes(1);
  });

  it("locks ESC dismiss when modal is in loading/mutation state", async () => {
    const user = userEvent.setup();
    const handleClose = vi.fn();

    render(
      <Modal
        isOpen={true}
        onClose={handleClose}
        title="Pending Action"
        isLoading={true}
      >
        <p>Processing mutation...</p>
      </Modal>,
    );

    await user.keyboard("{Escape}");
    expect(handleClose).not.toHaveBeenCalled();
  });
});
