import { describe, expect, it } from "vitest";
import { applyLink, contents, fileName, type SentItem } from "./api";

describe("fileName", () => {
  it("prefers the UTF-8 name", () => {
    const header = "attachment; filename=\"2026 Acme _ Tester.zip\"; filename*=UTF-8''2026%20Acme%20%E2%80%93%20Tester.zip";
    expect(fileName(header, "x.zip")).toBe("2026 Acme – Tester.zip");
  });
  it("falls back to the plain name, then to the given one", () => {
    expect(fileName('attachment; filename="a.zip"', "x.zip")).toBe("a.zip");
    expect(fileName(null, "x.zip")).toBe("x.zip");
  });
});

describe("contents", () => {
  it("lists the PDF files of each mode", () => {
    const all = ["letter", "cv", "sheet", "certificates"] as const;
    expect(contents("bundle", [...all])).toEqual(["cover letter + CV + project sheet", "certificates"]);
    expect(contents("bundle_cv", [...all])).toEqual(["cover letter + project sheet", "CV", "certificates"]);
    expect(contents("cv_application", [...all])).toEqual(["CV", "cover letter + project sheet + certificates"]);
    expect(contents("cv_application", ["letter", "cv", "certificates"])).toEqual(["CV", "cover letter + certificates"]);
    expect(contents("single", [...all])).toEqual(["cover letter + CV + project sheet + certificates"]);
    expect(contents("separate", [...all])).toHaveLength(4);
  });
  it("leaves out what is missing", () => {
    expect(contents("bundle", ["letter", "cv"])).toEqual(["cover letter + CV"]);
  });
});

describe("applyLink", () => {
  const item = (apply: SentItem["to"]["apply"]) => ({ to: { apply } }) as SentItem;
  it("says whether it leads to the job or only to the career page", () => {
    const url = "https://www.beispiel.example/jobs/7";
    expect(applyLink(item({ url, status: "confirmed", note: "" }))).toEqual({ url, label: "Apply on company site" });
    expect(applyLink(item({ url, status: "not_found", note: "" }))?.label).toBe("Career page");
  });
  it("offers nothing when no page is known", () => {
    expect(applyLink(item(null))).toBeNull();
    expect(applyLink(item({ url: "", status: "not_found", note: "" }))).toBeNull();
  });
});
