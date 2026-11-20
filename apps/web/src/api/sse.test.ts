import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { connectReviewStream } from "./sse";
import type { ReviewStreamEvent } from "./types";

describe("connectReviewStream SSE Reader", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("parses valid SSE event frames including CRLF and chunk splitting", async () => {
    const eventsReceived: ReviewStreamEvent[] = [];

    const chunk1 =
      'event: node_start\r\ndata: {"review_id": "rev-1", "timestamp": "2026-11-20T00:00:00Z", "event": "node_start", "node": "ingest_diff"}\r\n\r\n';
    const chunk2 =
      'event: node_start\ndata: {"review_id": "rev-1", "timestamp": "2026-11-20T00:00:01Z", "event": "node_start", "node": "parse_and_redact"}\n\n';

    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(chunk1));
        controller.enqueue(new TextEncoder().encode(chunk2));
        controller.close();
      },
    });

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
      ok: true,
      status: 200,
      body: stream,
    } as unknown as Response);

    const unsubscribe = connectReviewStream("rev-1", {
      onEvent: (e) => eventsReceived.push(e),
      autoReconnect: false,
    });

    // Give reader time to process microtasks
    await new Promise((r) => setTimeout(r, 50));
    unsubscribe();

    expect(eventsReceived).toHaveLength(2);
    expect(eventsReceived[0]?.event).toBe("node_start");
    expect((eventsReceived[0] as { node?: string })?.node).toBe("ingest_diff");
    expect((eventsReceived[1] as { node?: string })?.node).toBe(
      "parse_and_redact",
    );
  });

  it("ignores heartbeat comment lines (: ping)", async () => {
    const eventsReceived: ReviewStreamEvent[] = [];

    const chunks = [
      ": ping\n\n",
      'event: node_start\ndata: {"review_id": "rev-1", "timestamp": "2026-11-20T00:00:00Z", "event": "node_start", "node": "retrieve_guidelines"}\n\n',
      ": ping\n\n",
    ];

    const stream = new ReadableStream({
      start(controller) {
        for (const chunk of chunks) {
          controller.enqueue(new TextEncoder().encode(chunk));
        }
        controller.close();
      },
    });

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
      ok: true,
      status: 200,
      body: stream,
    } as unknown as Response);

    const unsubscribe = connectReviewStream("rev-1", {
      onEvent: (e) => eventsReceived.push(e),
      autoReconnect: false,
    });

    await new Promise((r) => setTimeout(r, 50));
    unsubscribe();

    expect(eventsReceived).toHaveLength(1);
    expect((eventsReceived[0] as { node?: string })?.node).toBe(
      "retrieve_guidelines",
    );
  });

  it("dispatches finding_discovered and terminates on completed event", async () => {
    const eventsReceived: ReviewStreamEvent[] = [];
    let closed = false;

    const frames =
      'event: finding_discovered\ndata: {"review_id": "rev-1", "timestamp": "2026-11-20T00:00:00Z", "event": "finding_discovered", "finding": {"category": "security", "severity": "critical", "file_path": "auth.py", "line_start": 10, "line_end": 10, "title": "Hardcoded Secret", "description": "Token leak", "confidence_score": 1.0, "status": "open", "dedupe_fingerprint": "fp1", "review_id": "rev-1"}}\n\n' +
      'event: completed\ndata: {"review_id": "rev-1", "timestamp": "2026-11-20T00:00:02Z", "event": "completed", "summary": {"overall_risk": "critical", "score": 40, "executive_summary": "Done"}, "findings_count": 1}\n\n';

    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(frames));
        controller.close();
      },
    });

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
      ok: true,
      status: 200,
      body: stream,
    } as unknown as Response);

    connectReviewStream("rev-1", {
      onEvent: (e) => eventsReceived.push(e),
      onClose: () => {
        closed = true;
      },
      autoReconnect: false,
    });

    await new Promise((r) => setTimeout(r, 50));

    expect(eventsReceived).toHaveLength(2);
    expect(eventsReceived[0]?.event).toBe("finding_discovered");
    expect(eventsReceived[1]?.event).toBe("completed");
    expect(closed).toBe(true);
  });

  it("handles abort cleanly without emitting unhandled errors", async () => {
    let errorCalled = false;

    vi.spyOn(globalThis, "fetch").mockImplementationOnce((_url, init) => {
      return new Promise((_, reject) => {
        init?.signal?.addEventListener("abort", () => {
          const abortError = new Error("The operation was aborted");
          abortError.name = "AbortError";
          reject(abortError);
        });
      });
    });

    const unsubscribe = connectReviewStream("rev-1", {
      onEvent: () => {},
      onError: () => {
        errorCalled = true;
      },
      autoReconnect: false,
    });

    unsubscribe();
    await new Promise((r) => setTimeout(r, 20));

    expect(errorCalled).toBe(false);
  });
});
