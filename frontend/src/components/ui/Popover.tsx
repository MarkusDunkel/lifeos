import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { place } from "./placement";
import type { Placement } from "./placement";

/**
 * Shows ``content`` in a small window while the pointer rests on the children or the keyboard
 * focus is in them. The window explains; it cannot be clicked (what it says is also behind
 * the click on the thing itself), so it never gets in the way.
 */
export function Hover({
  content,
  className = "",
  children,
}: {
  content: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  const anchor = useRef<HTMLSpanElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const timer = useRef<number | undefined>(undefined);
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState<Placement | null>(null);

  const show = (delay: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setOpen(true), delay);
  };
  const hide = () => {
    window.clearTimeout(timer.current);
    setOpen(false);
    setAt(null);
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);

  useLayoutEffect(() => {
    if (!open || !anchor.current || !panel.current) return;
    const a = anchor.current.getBoundingClientRect();
    const p = panel.current.getBoundingClientRect();
    setAt(
      place(
        { left: a.left, top: a.top, width: a.width, height: a.height },
        { width: p.width, height: p.height },
        { width: window.innerWidth, height: window.innerHeight },
      ),
    );
  }, [open, content]);

  useEffect(() => {
    if (!open) return;
    const close = () => hide();
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [open]);

  return (
    <span
      ref={anchor}
      className={`inline-flex ${className}`}
      onPointerEnter={(e) => e.pointerType === "mouse" && show(250)}
      onPointerLeave={hide}
      onPointerDown={hide}
      onFocus={() => show(0)}
      onBlur={hide}
    >
      {children}
      {open &&
        createPortal(
          <div
            ref={panel}
            role="tooltip"
            style={{ left: at?.left ?? 0, top: at?.top ?? 0, visibility: at ? "visible" : "hidden" }}
            className="pointer-events-none fixed z-[60] max-h-[70vh] w-80 max-w-[calc(100vw-1rem)] overflow-hidden rounded-xl border border-slate-200 bg-white p-3 text-left text-xs font-normal whitespace-normal text-slate-700 shadow-xl dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
          >
            {content}
          </div>,
          document.body,
        )}
    </span>
  );
}
