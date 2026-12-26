import createClient, { type Middleware } from "openapi-fetch";

import type { paths } from "./schema";

export interface SomniaClientOptions {
  baseUrl: string;
  token: string;
  middleware?: Middleware[];
}

export function createSomniaClient({ baseUrl, token, middleware = [] }: SomniaClientOptions) {
  const api = createClient<paths>({
    baseUrl,
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
    redirect: "error",
  });
  for (const mw of middleware) {
    api.use(mw);
  }
  return api;
}

export class ApiError extends Error {
  constructor(readonly status: number) {
    super(`Somnia API request failed (${status})`);
  }
}

export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.data === undefined) {
    throw new ApiError(result.response.status);
  }
  return result.data;
}
