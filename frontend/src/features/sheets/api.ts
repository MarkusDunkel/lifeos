import { queryOptions } from "@tanstack/react-query";
import { api, qs } from "../../lib/api";

export type SheetVersion = {
  n: number;
  date: string;
  note?: string;
  sha: string;
  used_by: { name: string; company: string; sent: string }[];
};

export type Sheet = {
  slug: string;
  title: string;
  focus: string;
  default: boolean;
  forked_from: { slug: string; version: number | null } | null;
  versions: SheetVersion[];
  latest: number | null;
  changed: boolean; // the working copy differs from the last version
  source_sha: string;
  review: string; // the sheet's review package
};

export const sheetsQuery = queryOptions({
  queryKey: ["sheets", "list"],
  queryFn: () => api<Sheet[]>("/api/sheets"),
});

export const sheetQuery = (slug: string) =>
  queryOptions({
    queryKey: ["sheets", "one", slug],
    queryFn: () => api<Sheet>(`/api/sheets/${slug}`),
  });

/** The PDF of the working copy (``version`` omitted) or of a published version. */
export const pdfUrl = (slug: string, version?: number, extra: Record<string, string> = {}) =>
  `/api/sheets/${slug}/pdf?${qs({ ...(version ? { version: String(version) } : {}), ...extra })}`;

export const publish = (slug: string, note: string) => api<Sheet>(`/api/sheets/${slug}/versions`, { method: "POST", json: { note } });
export const fork = (slug: string, title: string) => api<Sheet>(`/api/sheets/${slug}/fork`, { method: "POST", json: { title } });
export const setDefault = (slug: string) => api<Sheet>(`/api/sheets/${slug}/default`, { method: "POST" });

export type ApplicationSheet = {
  folder: string;
  sheet: string; // a slug or "none"
  options: string[];
  sent: { sheet: { slug: string; version: number } | null } | null;
};

export const applicationSheetQuery = (folder: string) =>
  queryOptions({
    queryKey: ["sheets", "application", folder],
    queryFn: () => api<ApplicationSheet>(`/api/applications/sheet?${qs({ folder })}`),
    retry: false,
  });

export const setApplicationSheet = (folder: string, sheet: string) =>
  api<ApplicationSheet>(`/api/applications/sheet?${qs({ folder })}`, { method: "PUT", json: { sheet } });

export type ApplicationAddress = {
  folder: string;
  address: string; // key of the chosen sender address, "" when none are set up
  options: { key: string; label: string; street: string; city: string }[];
  sent: boolean;
};

export const applicationAddressQuery = (folder: string) =>
  queryOptions({
    queryKey: ["sheets", "address", folder],
    queryFn: () => api<ApplicationAddress>(`/api/applications/address?${qs({ folder })}`),
    retry: false,
  });

export const setApplicationAddress = (folder: string, address: string) =>
  api<ApplicationAddress>(`/api/applications/address?${qs({ folder })}`, { method: "PUT", json: { address } });

/** Whether a review package is an application (they live in one folder of the vault). */
export const isApplication = (path: string) => /^ready\/knowledge\/Career\/Applications\/[^/]+$/.test(path) && !/\/(Archive|Examples)$/.test(path);
