/**
 * Standard HTTP error with status code, API error code, and detailed message.
 */
export class ApiError extends Error {
  status: number;
  code: string;
  detail: string;
  errors?: unknown[];

  constructor(
    status: number,
    code: string,
    detail: string,
    errors?: unknown[],
  ) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.errors = errors;
  }
}

/**
 * Parse an error response body into an ApiError.
 */
export function toApiError(status: number, data?: unknown): ApiError {
  if (data && typeof data === "object") {
    const obj = data as Record<string, unknown>;
    const code = typeof obj.code === "string" ? obj.code : "api_error";
    const detail =
      typeof obj.detail === "string"
        ? obj.detail
        : "An unexpected error occurred";
    const errors = Array.isArray(obj.errors) ? obj.errors : undefined;
    return new ApiError(status, code, detail, errors);
  }

  const defaultCode =
    status === 404 ? "not_found" : status === 409 ? "conflict" : "http_error";
  return new ApiError(status, defaultCode, `HTTP error ${status}`);
}

/**
 * Standard typed JSON fetch utility.
 */
export async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (
    !headers.has("Content-Type") &&
    options.body &&
    typeof options.body === "string"
  ) {
    headers.set("Content-Type", "application/json");
  }

  let response: Response;
  try {
    response = await fetch(path, {
      ...options,
      headers,
    });
  } catch {
    throw new ApiError(0, "network_error", "Failed to connect to API server");
  }

  if (response.status === 204) {
    return undefined as unknown as T;
  }

  let data: unknown;
  const contentType = response.headers.get("content-type");
  if (contentType && contentType.includes("application/json")) {
    try {
      data = await response.json();
    } catch {
      data = undefined;
    }
  } else {
    data = await response.text();
  }

  if (!response.ok) {
    throw toApiError(response.status, data);
  }

  return data as T;
}
