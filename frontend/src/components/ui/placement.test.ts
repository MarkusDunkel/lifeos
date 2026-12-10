import { describe, expect, it } from "vitest";
import { place } from "./placement";

const viewport = { width: 1000, height: 600 };
const size = { width: 320, height: 200 };

describe("place", () => {
  it("goes below the anchor, centred on it", () => {
    const at = place({ left: 400, top: 100, width: 60, height: 30 }, size, viewport);
    expect(at).toEqual({ left: 270, top: 138, side: "below" });
  });
  it("goes above when there is no room below", () => {
    const at = place({ left: 400, top: 500, width: 60, height: 30 }, size, viewport);
    expect(at.side).toBe("above");
    expect(at.top).toBe(292);
  });
  it("stays inside the viewport at the edges", () => {
    expect(place({ left: 0, top: 100, width: 40, height: 30 }, size, viewport).left).toBe(8);
    expect(place({ left: 980, top: 100, width: 20, height: 30 }, size, viewport).left).toBe(672);
  });
  it("takes the side with more room when it fits nowhere", () => {
    const tall = { width: 320, height: 500 };
    const at = place({ left: 400, top: 350, width: 60, height: 30 }, tall, viewport);
    expect(at.side).toBe("above");
    expect(at.top).toBe(8);
  });
});
