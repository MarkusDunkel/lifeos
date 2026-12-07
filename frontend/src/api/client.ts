// Typed API client generated from the backend contract (`openapi.json` at the repo root).
// New and touched API calls go through `client`; `lib/api.ts` is the older untyped helper.
import createClient, { type Middleware } from "openapi-fetch";
import { ApiError, UNAUTHORIZED_EVENT } from "../lib/api";
import type { components, paths } from "./schema.gen";

export type Schemas = components["schemas"];

const reportUnauthorized: Middleware = {
  onResponse({ request, response }) {
    if (response.status === 401 && !new URL(request.url).pathname.startsWith("/api/auth/")) {
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    }
  },
};

export const client = createClient<paths>({
  baseUrl: typeof window === "undefined" ? "" : window.location.origin,
  credentials: "same-origin",
});
client.use(reportUnauthorized);

/** The response body of a successful call; throws `ApiError` like `lib/api.ts` otherwise. */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await call;
  if (!response.ok) throw new ApiError(response.status, error);
  return data as T;
}
