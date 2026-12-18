import { describe, expect, it } from "vitest";
import { contents, fileName } from "./api";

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
    expect(contents("single", [...all])).toEqual(["cover letter + CV + project sheet + certificates"]);
    expect(contents("separate", [...all])).toHaveLength(4);
  });
  it("leaves out what is missing", () => {
    expect(contents("bundle", ["letter", "cv"])).toEqual(["cover letter + CV"]);
  });
});
