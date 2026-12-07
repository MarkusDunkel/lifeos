import { queryOptions } from "@tanstack/react-query";
import { client, type Schemas, unwrap } from "../../api/client";
import type { NewItem, RoundsApi } from "../review/ReviewPane";

export type PackageInfo = Schemas["PackageInfoOut"];
export type ReviewDocument = Schemas["ReviewDocumentOut"];
export type ViewType = ReviewDocument["view"];
export type ReviewPackage = Schemas["ReviewPackageOut"];
export type SendResult = Schemas["SendResultOut"];

export const packagesQuery = queryOptions({
  queryKey: ["reviews", "list"],
  queryFn: () => unwrap(client.GET("/api/reviews")),
});

export const packageQuery = (path: string) =>
  queryOptions({
    queryKey: ["reviews", "package", path],
    queryFn: () => unwrap(client.GET("/api/reviews/package", { params: { query: { path } } })),
  });

const qs = (params: Record<string, string>) => new URLSearchParams(params).toString();

export const viewUrl = (path: string, doc: number, version: string) =>
  `/api/reviews/view?${qs({ path, doc: String(doc), v: version.slice(0, 12) })}`;

/** A GitHub link for ``owner/repo#12``. */
export function ticketUrl(ref: string): string | null {
  const m = /^([\w.-]+\/[\w.-]+)#(\d+)$/.exec(ref.trim());
  return m ? `https://github.com/${m[1]}/issues/${m[2]}` : null;
}

export function roundsApi(path: string, doc: number): RoundsApi {
  const ref = { path, doc };
  return {
    invalidate: ["reviews"],
    round: (round) =>
      queryOptions({
        queryKey: ["reviews", "round", path, doc, round],
        queryFn: () => unwrap(client.GET("/api/reviews/round", { params: { query: { path, doc, round } } })),
      }),
    start: () => unwrap(client.POST("/api/reviews/rounds", { body: ref })),
    add: (round, item: NewItem) => unwrap(client.POST("/api/reviews/rounds/items", { body: { ...ref, round, ...item } })),
    update: (round, id, feedback) =>
      unwrap(client.PUT("/api/reviews/rounds/items", { body: { ...ref, round, id, feedback } })),
    remove: (round, id) => unwrap(client.POST("/api/reviews/rounds/items/delete", { body: { ...ref, round, id } })),
    // no `seal`: rounds of a package are sealed together by "Send feedback"
    discard: (round) => unwrap(client.POST("/api/reviews/rounds/discard", { body: { ...ref, round } })),
  };
}

/** Post the open comments of all documents to the package's ticket and seal their rounds. */
export const sendFeedback = (path: string) => unwrap(client.POST("/api/reviews/send", { body: { path } }));

/** Comments in open drafts, counted once per file (two documents may share a source). */
export function pendingComments(docs: ReviewDocument[]): number {
  const seen = new Set<string>();
  let count = 0;
  for (const d of docs) {
    const draft = d.rounds.find((r) => r.editable);
    if (!draft || seen.has(d.source)) continue;
    seen.add(d.source);
    count += draft.items;
  }
  return count;
}
