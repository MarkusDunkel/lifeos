import { ArrowRight } from "lucide-react";
import { Fragment, type ReactNode } from "react";
import type { Status } from "./api";
import { CANVAS } from "./circle";
import type { Edge, Point } from "./circle";
import { STATUS_STYLE } from "./status";

/**
 * Draws blocks and the contracts between them. Two arrangements: a row (a chain), and a ring
 * (the inside of a process that repeats). What a block and a contract look like is theirs;
 * the graph only says where they go.
 */

/** A chain from left to right: block, contract, block, … (top to bottom on a phone). */
export function RowGraph({
  blocks,
  between,
}: {
  /** The blocks in order. */
  blocks: { id: string; node: ReactNode }[];
  /** What lies between a block and the next one (its contract), by the id of the first. */
  between: (from: string, to: string) => ReactNode;
}) {
  return (
    <div className="flex flex-col items-stretch gap-2 lg:flex-row lg:items-center">
      {blocks.map((block, i) => {
        const next = blocks[i + 1];
        return (
          <Fragment key={block.id}>
            {block.node}
            {next && (
              <div className="flex shrink-0 flex-row items-center justify-center gap-1 lg:flex-col">
                {between(block.id, next.id)}
                <ArrowRight className="size-4 shrink-0 rotate-90 text-slate-300 lg:rotate-0" />
              </div>
            )}
          </Fragment>
        );
      })}
    </div>
  );
}

const percent = (p: Point) => ({ left: `${(p.x / CANVAS.width) * 100}%`, top: `${(p.y / CANVAS.height) * 100}%` });

/**
 * The inside of a process: blocks at fixed places, one line per contract in the colour of
 * that contract, its chip in the middle of the line.
 */
export function RingGraph({
  label,
  places,
  edges,
  block,
  chip,
  status,
  footer,
}: {
  label: string;
  places: Record<string, Point>;
  edges: Edge[];
  block: (id: string) => ReactNode;
  chip: (edge: Edge) => ReactNode;
  /** How the contract of an edge stands (it colours the line). */
  status: (edge: Edge) => Status;
  footer?: ReactNode;
}) {
  return (
    <div className="overflow-x-auto rounded-xl border border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-900/40">
      <div className="relative min-w-[680px]" style={{ aspectRatio: `${CANVAS.width} / ${CANVAS.height}` }} role="group" aria-label={label}>
        <svg viewBox={`0 0 ${CANVAS.width} ${CANVAS.height}`} className="absolute inset-0 size-full" aria-hidden="true">
          <defs>
            {(Object.keys(STATUS_STYLE) as Status[]).map((s) => (
              <marker key={s} id={`room-arrow-${s}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                <path d="M0 0 10 5 0 10z" fill={STATUS_STYLE[s].stroke} />
              </marker>
            ))}
          </defs>
          {edges.map((edge) => {
            const s = status(edge);
            return (
              <line
                key={`${edge.contract}-${edge.from}-${edge.to}`}
                x1={edge.a.x}
                y1={edge.a.y}
                x2={edge.b.x}
                y2={edge.b.y}
                stroke={STATUS_STYLE[s].stroke}
                strokeWidth={s === "grey" ? 1.5 : 2.5}
                strokeDasharray={s === "grey" ? "4 5" : undefined}
                markerEnd={`url(#room-arrow-${s})`}
              />
            );
          })}
        </svg>
        {Object.entries(places).map(([id, at]) => (
          <div key={id} className="absolute -translate-x-1/2 -translate-y-1/2" style={percent(at)}>
            {block(id)}
          </div>
        ))}
        {edges.map((edge) => (
          <div key={`chip-${edge.contract}-${edge.from}-${edge.to}`} className="absolute -translate-x-1/2 -translate-y-1/2" style={percent(edge.chip)}>
            {chip(edge)}
          </div>
        ))}
        {footer && <div className="absolute right-3 bottom-2 text-xs text-sky-600">{footer}</div>}
      </div>
    </div>
  );
}
