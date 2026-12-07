import { queryOptions } from "@tanstack/react-query";
import { client, type Schemas, unwrap } from "../../api/client";

export type RoundInfo = Schemas["RoundInfoOut"];
export type ReportInfo = Schemas["ReportInfoOut"];
export type ReportDoc = Schemas["ReportDocOut"];
export type Scope = Schemas["FeedbackItemOut"]["scope"];
/** An area of the rendered view: page (1-based) and a rectangle in percent of the page. */
export type Region = Schemas["RegionOut"];
export type FeedbackItem = Schemas["FeedbackItemOut"];
export type RoundData = Schemas["RoundOut"];
export type Sealed = Schemas["SealedOut"];

export const reportsQuery = queryOptions({
  queryKey: ["workspaces", "list"],
  queryFn: () => unwrap(client.GET("/api/workspaces")),
});

export const reportQuery = (path: string) =>
  queryOptions({
    queryKey: ["workspaces", "file", path],
    queryFn: () => unwrap(client.GET("/api/workspaces/file", { params: { query: { path } } })),
  });

export const roundQuery = (name: string, round: string) =>
  queryOptions({
    queryKey: ["workspaces", "round", name, round],
    queryFn: () => unwrap(client.GET("/api/workspaces/round", { params: { query: { name, round } } })),
  });

export const startRound = (name: string) => unwrap(client.POST("/api/workspaces/rounds", { body: { name } }));

export const addItem = (
  name: string,
  round: string,
  item: { start_line: number; end_line: number; scope: Scope; feedback: string; quote?: string },
) => {
  const { start_line, end_line, scope, feedback, quote } = item;
  // Reports have no rendered pages; the API takes only comments on lines or on selected text.
  if (scope === "rendered-region") {
    return Promise.reject(new Error("Area comments are not available on reports"));
  }
  return unwrap(
    client.POST("/api/workspaces/rounds/items", {
      body: { name, round, start_line, end_line, scope, feedback, quote },
    }),
  );
};

export const updateItem = (name: string, round: string, id: string, feedback: string) =>
  unwrap(client.PUT("/api/workspaces/rounds/items", { body: { name, round, id, feedback } }));

export const deleteItem = (name: string, round: string, id: string) =>
  unwrap(client.POST("/api/workspaces/rounds/items/delete", { body: { name, round, id } }));

export const sealRound = (name: string, round: string) =>
  unwrap(client.POST("/api/workspaces/rounds/seal", { body: { name, round } }));

export const discardRound = (name: string, round: string) =>
  unwrap(client.POST("/api/workspaces/rounds/discard", { body: { name, round } }));
