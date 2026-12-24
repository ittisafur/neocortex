/** Same-origin fetch wrapper with session cookies. */

import { demoAwareMessage } from "@/lib/demo";

const BASE = "";

export class ApiError extends Error {
  readonly status: number;
  readonly body: unknown;

  constructor(status: number, message: string, body?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

export type ApiOptions = Omit<RequestInit, "body"> & {
  body?: unknown;
};

async function request<T = unknown>(path: string, options: ApiOptions = {}): Promise<T> {
  const { body, headers, ...rest } = options;
  const init: RequestInit = {
    credentials: "include",
    ...rest,
    headers: {
      ...(body !== undefined ? { "content-type": "application/json" } : {}),
      ...headers,
    },
  };

  if (body !== undefined) {
    init.body = JSON.stringify(body);
  }

  const res = await fetch(`${BASE}${path}`, init);
  const text = await res.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }

  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    if (typeof parsed === "object" && parsed !== null) {
      const obj = parsed as { error?: unknown; detail?: unknown };
      if (typeof obj.error === "string" && obj.error) message = demoAwareMessage(obj.error);
      else if (typeof obj.detail === "string" && obj.detail) {
        message = demoAwareMessage(obj.detail);
      }
    }
    throw new ApiError(res.status, message, parsed);
  }

  return parsed as T;
}

type ApiClient = {
  <T = unknown>(path: string, options?: ApiOptions): Promise<T>;
  get: <T = unknown>(path: string, init?: Omit<ApiOptions, "body" | "method">) => Promise<T>;
  post: <T = unknown>(
    path: string,
    body?: unknown,
    init?: Omit<ApiOptions, "body" | "method">,
  ) => Promise<T>;
  put: <T = unknown>(
    path: string,
    body?: unknown,
    init?: Omit<ApiOptions, "body" | "method">,
  ) => Promise<T>;
};

export const api: ApiClient = Object.assign(request, {
  get: <T = unknown>(path: string, init?: Omit<ApiOptions, "body" | "method">) =>
    request<T>(path, { ...init, method: "GET" }),
  post: <T = unknown>(
    path: string,
    body?: unknown,
    init?: Omit<ApiOptions, "body" | "method">,
  ) => request<T>(path, { ...init, method: "POST", body }),
  put: <T = unknown>(
    path: string,
    body?: unknown,
    init?: Omit<ApiOptions, "body" | "method">,
  ) => request<T>(path, { ...init, method: "PUT", body }),
});
