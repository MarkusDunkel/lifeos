/** Where a popover goes: pure geometry, so it can be tested without a browser. */

export type Box = { left: number; top: number; width: number; height: number };
export type Size = { width: number; height: number };
export type Placement = { left: number; top: number; side: "below" | "above" };

/**
 * Place a popover of ``size`` at ``anchor`` inside ``viewport``: below the anchor when it
 * fits there, otherwise above when it fits there, otherwise on the side with more room.
 * Horizontally it is centred on the anchor and kept ``margin`` away from the edges.
 */
export function place(anchor: Box, size: Size, viewport: Size, gap = 8, margin = 8): Placement {
  const roomBelow = viewport.height - (anchor.top + anchor.height) - gap - margin;
  const roomAbove = anchor.top - gap - margin;
  const side: Placement["side"] =
    size.height <= roomBelow ? "below" : size.height <= roomAbove ? "above" : roomBelow >= roomAbove ? "below" : "above";
  const centred = anchor.left + anchor.width / 2 - size.width / 2;
  const left = Math.max(margin, Math.min(centred, viewport.width - size.width - margin));
  const wanted = side === "below" ? anchor.top + anchor.height + gap : anchor.top - gap - size.height;
  const top = Math.max(margin, Math.min(wanted, Math.max(margin, viewport.height - size.height - margin)));
  return { left, top, side };
}
