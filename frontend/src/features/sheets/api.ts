import { queryOptions } from "@tanstack/react-query";
import { client, type Schemas, unwrap } from "../../api/client";

export type Sheet = Schemas["SheetOut"];
export type SheetVersion = Schemas["SheetVersionOut"];

export const sheetsQuery = queryOptions({
  queryKey: ["sheets", "list"],
  queryFn: () => unwrap(client.GET("/api/sheets")),
});

export const sheetQuery = (slug: string) =>
  queryOptions({
    queryKey: ["sheets", "one", slug],
    queryFn: () => unwrap(client.GET("/api/sheets/{slug}", { params: { path: { slug } } })),
  });

/** The PDF of the working copy (``version`` omitted) or of a published version. */
export const pdfUrl = (slug: string, version?: number, extra: Record<string, string> = {}) =>
  `/api/sheets/${slug}/pdf?${new URLSearchParams({ ...(version ? { version: String(version) } : {}), ...extra })}`;

export const publish = (slug: string, note: string) =>
  unwrap(client.POST("/api/sheets/{slug}/versions", { params: { path: { slug } }, body: { note } }));

export const fork = (slug: string, title: string) =>
  // `slug` of the new sheet stays empty: the backend derives it from the title
  unwrap(client.POST("/api/sheets/{slug}/fork", { params: { path: { slug } }, body: { title, slug: "" } }));

export const setDefault = (slug: string) =>
  unwrap(client.POST("/api/sheets/{slug}/default", { params: { path: { slug } } }));

export type ApplicationSheet = Schemas["ApplicationSheetOut"];

export const applicationSheetQuery = (folder: string) =>
  queryOptions({
    queryKey: ["sheets", "application", folder],
    queryFn: () => unwrap(client.GET("/api/applications/sheet", { params: { query: { folder } } })),
    retry: false,
  });

export const setApplicationSheet = (folder: string, sheet: string) =>
  unwrap(client.PUT("/api/applications/sheet", { params: { query: { folder } }, body: { sheet } }));

export type ApplicationAddress = Schemas["ApplicationAddressOut"];

export const applicationAddressQuery = (folder: string) =>
  queryOptions({
    queryKey: ["sheets", "address", folder],
    queryFn: () => unwrap(client.GET("/api/applications/address", { params: { query: { folder } } })),
    retry: false,
  });

export const setApplicationAddress = (folder: string, address: string) =>
  unwrap(client.PUT("/api/applications/address", { params: { query: { folder } }, body: { address } }));

/** Whether a review package is an application (they live in one folder of the vault). */
export const isApplication = (path: string) => /^ready\/knowledge\/Career\/Applications\/[^/]+$/.test(path) && !/\/(Archive|Examples)$/.test(path);
