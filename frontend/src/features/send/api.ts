import { queryOptions } from "@tanstack/react-query";
import { api, ApiError, qs } from "../../lib/api";

/** How the download splits the documents into PDF files. */
export type Mode = "bundle" | "bundle_cv" | "cv_application" | "single" | "separate";
export const MODES: { id: Mode; label: string; hint: string }[] = [
  { id: "bundle", label: "Application + certificates", hint: "Cover letter, CV and project sheet in one PDF; the certificates in a second one" },
  { id: "bundle_cv", label: "Application + CV + certificates", hint: "Cover letter and project sheet in one PDF; the CV and the certificates as a PDF each" },
  { id: "cv_application", label: "CV + Application", hint: "The CV as its own PDF; cover letter, project sheet and certificates together in a second one" },
  { id: "single", label: "One PDF", hint: "Everything in a single PDF, the certificates at the end" },
  { id: "separate", label: "Separate PDFs", hint: "Cover letter, CV, project sheet and certificates as one PDF each" },
];

export type Part = "letter" | "cv" | "sheet" | "certificates";
const PART_LABEL: Record<Part, string> = { letter: "cover letter", cv: "CV", sheet: "project sheet", certificates: "certificates" };
const FILES: Record<Mode, Part[][]> = {
  bundle: [["letter", "cv", "sheet"], ["certificates"]],
  bundle_cv: [["letter", "sheet"], ["cv"], ["certificates"]],
  cv_application: [["cv"], ["letter", "sheet", "certificates"]],
  single: [["letter", "cv", "sheet", "certificates"]],
  separate: [["letter"], ["cv"], ["sheet"], ["certificates"]],
};

/** What the ZIP of an application will hold in a mode: one entry per PDF file. */
export function contents(mode: Mode, parts: Part[]): string[] {
  return FILES[mode]
    .map((file) => file.filter((p) => parts.includes(p)))
    .filter((file) => file.length > 0)
    .map((file) => file.map((p) => PART_LABEL[p]).join(" + "));
}

export type Certificates = { present: boolean; pages?: number; bytes?: number; modified?: number };

/** How sure a looked-up fact is; "" when nobody looked it up (applications of before). */
export type FactStatus = "confirmed" | "uncertain" | "not_found" | "owner" | "";
export type SentFact = { text: string; status: FactStatus; source: string; note: string };

export type SentItem = {
  folder: string;
  name: string;
  sent: string;
  company: string;
  position: string;
  place: string;
  contact: string;
  salutation: string;
  language: string;
  ticket: string;
  posting_url: string;
  sheet: { slug: string; version: number } | null;
  parts: Part[];
  /** Where to apply and to whom the letter went, with the pages this was taken from. */
  to: { apply: { url: string; status: FactStatus; note: string } | null; address: SentFact; contact: SentFact };
  mode: Mode; // how this application's download is split
  certificates_current: boolean; // none were kept when it was sent: today's file is added
};

export const STATUS: Record<Exclude<FactStatus, "">, { label: string; tone: "ok" | "warn" | "neutral"; title: string }> = {
  confirmed: { label: "confirmed", tone: "ok", title: "Stated on a page of the company or an official register" },
  uncertain: { label: "uncertain", tone: "warn", title: "Found, but not confirmed by the company itself" },
  not_found: { label: "not found", tone: "warn", title: "Research found no page that states it" },
  owner: { label: "your own", tone: "neutral", title: "You changed or stated this yourself" },
};

/** The link to apply: the job on the company's site, else its career page. */
export function applyLink(item: SentItem): { url: string; label: string } | null {
  const apply = item.to.apply;
  if (!apply?.url) return null;
  return { url: apply.url, label: apply.status === "not_found" ? "Career page" : "Apply on company site" };
}

export type SentOverview = { items: SentItem[]; certificates: Certificates };

export const sentQuery = queryOptions({
  queryKey: ["sent"],
  queryFn: () => api<SentOverview>("/api/sent"),
});

export const CERTIFICATES_URL = "/api/sent/certificates";

export async function uploadCertificates(file: File): Promise<Certificates> {
  const res = await fetch(CERTIFICATES_URL, {
    method: "PUT",
    body: file,
    headers: { "Content-Type": "application/pdf" },
    credentials: "same-origin",
  });
  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, data);
  return data as Certificates;
}

/** The file name of a download from its ``Content-Disposition`` header. */
export function fileName(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (utf8) {
    try {
      return decodeURIComponent(utf8[1]);
    } catch {
      // fall through to the plain name
    }
  }
  const plain = /filename="([^"]+)"/i.exec(header);
  return plain ? plain[1] : fallback;
}

/** Fetch a file and hand it to the browser as a download. */
export async function download(url: string, fallback: string): Promise<void> {
  const res = await fetch(url, { credentials: "same-origin" });
  if (!res.ok) throw new ApiError(res.status, await res.json().catch(() => null));
  const blob = await res.blob();
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = fileName(res.headers.get("content-disposition"), fallback);
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
}

/** Download the application in its own mode. */
export const downloadApplication = (item: SentItem) => download(`/api/sent/download?${qs({ folder: item.folder })}`, `${item.name}.zip`);

export const setMode = (folder: string, mode: Mode) => api<{ folder: string; mode: Mode }>(`/api/sent/mode?${qs({ folder })}`, { method: "PUT", json: { mode } });
