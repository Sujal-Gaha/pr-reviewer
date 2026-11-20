import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Finding } from "../../api/types";
import { DiffViewer, parseUnifiedDiff } from "./DiffViewer";

describe("DiffViewer (DoD #1 Location Accuracy)", () => {
  const sampleDiff = `diff --git a/src/service.py b/src/service.py
index 111..222 100644
--- a/src/service.py
+++ b/src/service.py
@@ -10,4 +10,5 @@ def get_user():
     user = fetch()
-    return user.name
+    if not user:
+        return None
+    return user.email
`;

  const mockFindings: Finding[] = [
    {
      id: "f-null",
      review_id: "rev-1",
      category: "correctness",
      severity: "medium",
      file_path: "src/service.py",
      line_start: 11,
      line_end: 12,
      title: "Potential Null Pointer Exception",
      description: "Ensure user is not null before accessing fields.",
      confidence_score: 0.9,
      status: "open",
      dedupe_fingerprint: "fp-np",
    },
  ];

  it("parses unified git diff hunks and line coordinates", () => {
    const files = parseUnifiedDiff(sampleDiff);
    expect(files).toHaveLength(1);
    expect(files[0]?.filename).toBe("src/service.py");
    expect(files[0]?.hunks).toHaveLength(1);
    expect(files[0]?.additions).toBe(3);
    expect(files[0]?.deletions).toBe(1);
  });

  it("anchors inline findings directly below the modified line numbers (DoD #1)", () => {
    render(<DiffViewer diffText={sampleDiff} findings={mockFindings} />);

    // File header
    expect(screen.getByText("src/service.py")).toBeInTheDocument();

    // Modified code text
    expect(screen.getByText(/if not user:/)).toBeInTheDocument();
    expect(screen.getByText(/return user\.name/)).toBeInTheDocument();

    // Finding anchored inline in the table
    expect(
      screen.getByText("Potential Null Pointer Exception"),
    ).toBeInTheDocument();
    expect(screen.getByText(/src\/service\.py:L11–12/)).toBeInTheDocument();
  });
});
