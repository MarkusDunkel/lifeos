import { queryOptions } from "@tanstack/react-query";
import { client, type Schemas, unwrap } from "../../api/client";
import { ApiError, qs } from "../../lib/api";

/** How the download splits the documents into PDF files. */
export type Mode = Schemas["SentModeOut"]["mode"];
export const MODES: { id: Mode; label: string; hint: string }[] = [
  { id: "bundle", label: "Application + certificates", hint: "Cover letter, CV and project sheet in one PDF; the certificates in a second one" },
  { id: "single", label: "One PDF", hint: "Everything in a single PDF, the certificates at the end" },
  { id: "separate", label: "Separate PDFs", hint: "Cover letter, CV, project sheet and certificates as one PDF each" },
];

export type SentItem = Schemas["SentItemOut"];
export type SentOverview = Schemas["SentOverviewOut"];
export type Certificates = Schemas["CertificatesOut"];
export type Part = SentItem["parts"][number];
const PART_LABEL: Record<Part, string> = { letter: "cover letter", cv: "CV", sheet: "project sheet", certificates: "certificates" };
const FILES: Record<Mode, Part[][]> = {
  bundle: [["letter", "cv", "sheet"], ["certificates"]],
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

export const sentQuery = queryOptions({
  queryKey: ["sent"],
  queryFn: () => unwrap(client.GET("/api/sent")),
});

export const CERTIFICATES_URL = "/api/sent/certificates";

/** The body is the PDF itself, not JSON: sent with a plain `fetch`, the answer typed by the contract. */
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

export const setMode = (folder: string, mode: Mode) =>
  unwrap(client.PUT("/api/sent/mode", { params: { query: { folder } }, body: { mode } }));
