import { useQuery } from "@tanstack/react-query";
import { Bot, Database, FileInput, Hand, Layers, type LucideIcon, Workflow } from "lucide-react";
import { Hover } from "../../components/ui";
import type { Status } from "./api";
import { blockDef, definitionsQuery, kindLabel, kindMeaning, statusLabel } from "./definitions";
import type { BlockKind } from "./definitions";
import { STATUS_STYLE } from "./status";

const KIND_ICON: Record<BlockKind, LucideIcon> = {
  source: FileInput,
  process: Workflow,
  dataset: Database,
  actionable: Hand,
};

/**
 * One block of the room: a source, a process, a dataset or an actionable. It looks the same
 * in the chain and inside a process. Its name and what it is come from its file in the vault.
 */
export function Block({
  id,
  label,
  kind,
  status = "grey",
  note,
  count,
  working = false,
  selected = false,
  compact = false,
  onOpen,
}: {
  id: string;
  /** Used when the vault has no definition for this block (blocks of earlier circles). */
  label?: string;
  kind?: BlockKind;
  status?: Status;
  /** A line below the name (what waits here, what it is doing). */
  note?: string;
  /** How often it has worked in the run shown. */
  count?: number;
  working?: boolean;
  selected?: boolean;
  compact?: boolean;
  onOpen?: () => void;
}) {
  const defs = useQuery(definitionsQuery).data;
  const def = blockDef(defs, id);
  const shownKind = def?.kind ?? kind ?? "process";
  const name = def?.label ?? label ?? id;
  const shown: Status = working ? "running" : status;
  const style = STATUS_STYLE[shown];
  const Icon = def?.parent ? Bot : def?.inside ? Layers : KIND_ICON[shownKind];
  const calm = shown === "grey";
  const box = [
    "relative flex min-w-0 items-center gap-2 rounded-xl border text-left",
    compact ? "w-36 px-2.5 py-2" : "w-full px-3 py-3",
    shownKind === "actionable" ? "border-dashed" : "",
    calm ? "border-slate-300 bg-white dark:border-slate-700 dark:bg-slate-900" : style.box,
    selected ? "ring-2 ring-accent-500" : "",
    working ? "shadow-md" : "",
    onOpen ? "transition hover:shadow-sm" : "",
  ].join(" ");
  const body = (
    <>
      <Icon className={`size-4 shrink-0 ${calm ? "text-slate-400" : style.text}`} />
      <span className="min-w-0 flex-1">
        <span className="block text-[10px] leading-tight tracking-wide text-slate-400 uppercase">{kindLabel(defs?.vocabulary, shownKind)}</span>
        <span className={`block text-sm leading-tight font-medium ${compact ? "truncate" : "line-clamp-2 hyphens-auto"}`}>{name}</span>
        {note && <span className={`block truncate text-[11px] leading-tight ${calm ? "text-slate-500" : style.text}`}>{note}</span>}
      </span>
      {count !== undefined && count > 0 && (
        <span
          className={`absolute -top-2 -right-2 flex size-5 items-center justify-center rounded-full text-[11px] font-semibold text-white ${style.dot.replace(" animate-pulse", "")}`}
        >
          {count}
        </span>
      )}
      {(def?.problems.length ?? 0) > 0 && <span className="absolute -top-1 -left-1 size-2.5 rounded-full bg-amber-500" />}
    </>
  );
  const explain = (
    <div className="space-y-1.5">
      <div className="font-semibold">
        {name} <span className="font-normal text-slate-400">· {kindLabel(defs?.vocabulary, shownKind)}</span>
      </div>
      {def?.summary && <p>{def.summary}</p>}
      <p className="text-slate-500">{kindMeaning(defs?.vocabulary, shownKind)}</p>
      {!calm && <p className={style.text}>{statusLabel(defs?.vocabulary, shown)}</p>}
      {def?.inside && <p className="text-slate-500">It has an inside: click to see its blocks and contracts.</p>}
      {(def?.problems.length ?? 0) > 0 && <p className="text-amber-600">The starter version applies: {def?.problems.join("; ")}</p>}
    </div>
  );
  return (
    <Hover content={explain} className={compact ? "" : "min-w-0 flex-1"}>
      {onOpen ? (
        <button type="button" onClick={onOpen} className={box} aria-label={`${kindLabel(defs?.vocabulary, shownKind)} ${name}`}>
          {body}
        </button>
      ) : (
        <div className={box}>{body}</div>
      )}
    </Hover>
  );
}
