import type { ReviewStreamEvent } from "./types";

export interface StreamOptions {
  onEvent: (event: ReviewStreamEvent) => void;
  onError?: (error: Error) => void;
  onOpen?: () => void;
  onClose?: () => void;
  autoReconnect?: boolean;
}

/**
 * Connect to the review SSE stream with chunk parsing, heartbeat ignoring,
 * and exponential backoff reconnection.
 */
export function connectReviewStream(
  reviewId: string,
  options: StreamOptions,
): () => void {
  let isAborted = false;
  let abortController = new AbortController();
  let reconnectAttempts = 0;
  let reconnectTimeout: ReturnType<typeof setTimeout> | null = null;

  async function startStream() {
    if (isAborted) return;

    abortController = new AbortController();
    try {
      const baseUrl =
        typeof window !== "undefined" && window.location?.origin
          ? window.location.origin
          : "http://localhost:5173";
      const url = reviewId.startsWith("http")
        ? reviewId
        : `${baseUrl}/api/reviews/${reviewId}/stream`;

      const response = await fetch(url, {
        signal: abortController.signal,
        headers: {
          Accept: "text/event-stream",
        },
      });

      if (!response.ok) {
        throw new Error(`SSE connection failed with status ${response.status}`);
      }

      if (!response.body) {
        throw new Error("Response body is null");
      }

      options.onOpen?.();
      reconnectAttempts = 0;

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let currentEventType = "";
      let currentData = "";

      while (!isAborted) {
        const { value, done } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split(/\r?\n/);
        // The last element is the remaining partial line
        buffer = lines.pop() ?? "";

        for (const line of lines) {
          const trimmed = line.trim();
          if (!trimmed) {
            // Empty line indicates dispatching current event frame
            if (currentData) {
              try {
                const parsed = JSON.parse(currentData);
                const eventPayload: ReviewStreamEvent = {
                  ...parsed,
                  event: currentEventType || parsed.event,
                };
                options.onEvent(eventPayload);

                // Stop reconnection if event is terminal
                if (
                  eventPayload.event === "completed" ||
                  eventPayload.event === "error"
                ) {
                  isAborted = true;
                  options.onClose?.();
                  return;
                }
              } catch {
                // Ignore malformed JSON chunk
              }
            }
            currentEventType = "";
            currentData = "";
            continue;
          }

          // Ignore comment lines (e.g. ": ping")
          if (line.startsWith(":")) {
            continue;
          }

          if (line.startsWith("event:")) {
            currentEventType = line.slice(6).trim();
          } else if (line.startsWith("data:")) {
            const dataSlice = line.slice(5).trim();
            currentData = currentData
              ? `${currentData}\n${dataSlice}`
              : dataSlice;
          }
        }
      }

      options.onClose?.();
    } catch (err: unknown) {
      if (isAborted) return;

      const error = err instanceof Error ? err : new Error(String(err));
      if (error.name !== "AbortError") {
        options.onError?.(error);

        if (options.autoReconnect !== false && reconnectAttempts < 6) {
          const delay = Math.min(1000 * 2 ** reconnectAttempts, 15000);
          reconnectAttempts++;
          reconnectTimeout = setTimeout(startStream, delay);
        } else {
          options.onClose?.();
        }
      }
    }
  }

  startStream();

  return () => {
    isAborted = true;
    if (reconnectTimeout) {
      clearTimeout(reconnectTimeout);
    }
    abortController.abort();
  };
}
