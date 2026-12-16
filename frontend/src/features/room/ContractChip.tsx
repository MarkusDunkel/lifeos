import { useQuery } from "@tanstack/react-query";
import { Hover } from "../../components/ui";
import type { Status } from "./api";
import { bySide, contractDef, deadlineSpan, definitionsQuery, statusLabel } from "./definitions";
import type { ContractDef, Vocabulary } from "./definitions";
import { counters, STATUS_STYLE } from "./status";

/**
 * The one contract between two blocks: its short name, what it is called, and how it stands.
 * In the chain it counts the applications per colour; for one application or one run it shows
 * a single colour. Resting on it explains it; a click opens it.
 */
export function ContractChip({
  id,
  code,
  label,
  status,
  counts,
  detail,
  selected = false,
  compact = false,
  onOpen,
}: {
  id: string;
  /** Used when the vault has no definition for this contract (contracts of earlier circles). */
  code?: string;
  label?: string;
  status: Status;
  /** Applications per colour (the chain). Without it the chip shows one colour. */
  counts?: Partial<Record<Status, number>>;
  /** A contract about days: what the newest day found, in a few words (shown on hover). */
  detail?: string;
  selected?: boolean;
  /** Only the short name and the colour: inside a process, where space is tight. */
  compact?: boolean;
  onOpen?: () => void;
}) {
  const defs = useQuery(definitionsQuery).data;
  const def = contractDef(defs, id);
  const style = STATUS_STYLE[status];
  const shown = counts ? counters(counts) : [];
  const short = def?.code ?? code ?? id;
  const name = def?.label ?? label ?? "";
  const starter = (def?.problems.length ?? 0) > 0;
  return (
    <Hover
      content={<Explanation def={def} short={short} name={name} status={status} counts={shown} detail={detail} vocabulary={defs?.vocabulary} />}
    >
      <button
        type="button"
        onClick={onOpen}
        aria-label={`Contract ${short}${name ? `: ${name}` : ""}`}
        className={`relative flex flex-col items-center gap-0.5 rounded-lg border bg-white text-xs shadow-sm transition hover:shadow dark:bg-slate-900 ${compact ? "px-2 py-1" : "max-w-32 px-2.5 py-1.5"} ${style.box} ${selected ? "ring-2 ring-accent-500" : ""}`}
      >
        <span className="flex items-center gap-1.5 font-semibold">
          {!counts && <span className={`size-2 rounded-full ${style.dot}`} />}
          {short}
        </span>
        {!compact && name && <span className="line-clamp-2 text-center text-[11px] leading-tight text-slate-500 dark:text-slate-400">{name}</span>}
        {shown.length > 0 && (
          <span className="flex items-center gap-2">
            {shown.map(({ status: s, count }) => (
              <span key={s} className="inline-flex items-center gap-1 tabular-nums">
                <span className={`size-2 rounded-full ${STATUS_STYLE[s].dot}`} />
                {count}
              </span>
            ))}
          </span>
        )}
        {starter && <span className="absolute -top-1 -left-1 size-2.5 rounded-full bg-amber-500" />}
      </button>
    </Hover>
  );
}

function Explanation({
  def,
  short,
  name,
  status,
  counts,
  detail,
  vocabulary,
}: {
  def: ContractDef | undefined;
  short: string;
  name: string;
  status: Status;
  counts: { status: Status; count: number }[];
  detail?: string;
  vocabulary: Vocabulary | undefined;
}) {
  if (!def) {
    return (
      <div className="space-y-1">
        <div className="font-semibold">
          {short}
          {name && name !== short ? ` · ${name}` : ""}
        </div>
        <p className="text-slate-500">A contract of an earlier circle. Click to see what was stored.</p>
      </div>
    );
  }
  const sides = bySide(def.criteria);
  const deadline = deadlineSpan(def.deadlineMinutes);
  return (
    <div className="space-y-2">
      <div>
        <div className="font-semibold">
          {def.code} · {def.label}
        </div>
        <div className="text-slate-500">
          {def.senderLabel} → {def.receiverLabel}
        </div>
      </div>
      {def.summary && <p>{def.summary}</p>}
      {def.trigger && (
        <p className="text-slate-500">
          <b className="font-medium text-slate-600 dark:text-slate-300">When:</b> {def.trigger}
          {deadline && ` Deadline: ${deadline}.`}
        </p>
      )}
      <Criteria title={`${def.senderLabel} owes`} items={sides.written.map((c) => c.text)} />
      <Criteria title={`${def.receiverLabel} confirms`} items={sides.read.map((c) => c.text)} />
      {counts.length > 0 ? (
        <div className="space-y-0.5 border-t border-slate-100 pt-1.5 dark:border-slate-800">
          {counts.map(({ status: s, count }) => (
            <div key={s} className="flex items-start gap-1.5">
              <span className={`mt-1 size-2 shrink-0 rounded-full ${STATUS_STYLE[s].dot.replace(" animate-pulse", "")}`} />
              <span>
                <b className="font-medium">
                  {count} {statusLabel(vocabulary, s)}
                </b>
                <span className="text-slate-500"> · {vocabulary?.statuses?.[s]?.meaning}</span>
              </span>
            </div>
          ))}
          {vocabulary?.counters && <p className="pt-1 text-slate-500">{vocabulary.counters}</p>}
        </div>
      ) : (
        <p className={`border-t border-slate-100 pt-1.5 dark:border-slate-800 ${STATUS_STYLE[status].text}`}>
          {statusLabel(vocabulary, status)}
          <span className="text-slate-500"> · {vocabulary?.statuses?.[status]?.meaning}</span>
          {detail && <span className="block text-slate-600 dark:text-slate-300">{detail}</span>}
        </p>
      )}
      {def.problems.length > 0 && <p className="text-amber-600">The starter version applies: {def.problems.join("; ")}</p>}
    </div>
  );
}

function Criteria({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null;
  const shown = items.slice(0, 7);
  return (
    <div>
      <div className="font-medium text-slate-600 dark:text-slate-300">{title}</div>
      <ul className="list-disc space-y-0.5 pl-4 text-slate-600 dark:text-slate-300">
        {shown.map((text) => (
          <li key={text}>{text}</li>
        ))}
        {items.length > shown.length && <li className="list-none text-slate-400">and {items.length - shown.length} more</li>}
      </ul>
    </div>
  );
}
