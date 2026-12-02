import { Check, Minus, Pencil, X } from "lucide-react";
import { type ReactNode, useState } from "react";
import type { BlockStatus, DayView, PlanBlock } from "./api";
import { categoryHue, ownTitle, timeline } from "./format";
import { Button, inputClass } from "../../components/ui";

const STATUS_STYLE: Record<BlockStatus, string> = {
  planned: "",
  done: "",
  partial: "opacity-80",
  skipped: "opacity-50 line-through",
  removed: "hidden",
};

const TIME = "w-24 shrink-0 tabular-nums";

type OnStatus = (block: PlanBlock, status: BlockStatus, minutes?: number) => void;
type OnEdit = (block: PlanBlock, title: string, description: string) => Promise<unknown>;

/** One day: appointments (grey) and planned blocks (coloured by goal). With ``onStatus`` every
 * block gets check-in buttons (done / partly / skipped; a second click on the pressed one takes
 * the mark back); with ``onEdit`` the owner can say what
 * they will do in it (the part of the title after the goal, and the Google event's notes). */
export function Timeline({
  day,
  onStatus,
  onEdit,
  compact = false,
}: {
  day: DayView;
  onStatus?: OnStatus;
  onEdit?: OnEdit;
  compact?: boolean;
}) {
  const items = timeline(day);
  return (
    <ul className="space-y-1">
      {day.allDay.map((t) => (
        <li key={`all-${t}`} className="rounded-lg bg-slate-100 px-2 py-1 text-xs text-slate-600 dark:bg-slate-800 dark:text-slate-300">
          All day: {t}
        </li>
      ))}
      {items.length === 0 && <li className="text-sm text-slate-400">Nothing planned.</li>}
      {items.map((item) =>
        item.kind === "appointment" ? (
          <li
            key={`a-${item.start}-${item.appointment.title}`}
            className="flex gap-2 rounded-lg border border-slate-200 px-2 py-1 text-sm text-slate-600 dark:border-slate-700 dark:text-slate-300"
          >
            <span className={`${TIME} text-slate-400`}>
              {item.start}–{item.end}
            </span>
            <span className="min-w-0 flex-1">{item.appointment.title}</span>
            {!compact && <span className="shrink-0 text-xs text-slate-400">{item.appointment.calendar}</span>}
          </li>
        ) : (
          <BlockItem key={item.block.id} block={item.block} compact={compact} onStatus={onStatus} onEdit={onEdit} />
        ),
      )}
    </ul>
  );
}

function BlockItem({
  block,
  compact,
  onStatus,
  onEdit,
}: {
  block: PlanBlock;
  compact: boolean;
  onStatus?: OnStatus;
  onEdit?: OnEdit;
}) {
  const [mode, setMode] = useState<"view" | "edit" | "partial">("view");
  const hue = categoryHue(block.category);
  // a second click on the pressed button takes the mark back
  const mark = (status: BlockStatus) => onStatus?.(block, block.status === status ? "planned" : status);
  const style = { background: `hsl(${hue} 70% 50% / 0.14)`, borderLeft: `3px solid hsl(${hue} 65% 45%)` };
  const time = (
    <span className={TIME}>
      {block.start}–{block.end}
    </span>
  );

  if (mode === "edit" && onEdit) {
    return (
      <li className="space-y-2 rounded-lg px-2 py-2 text-sm" style={style}>
        <EditForm block={block} time={time} onSave={(title, text) => onEdit(block, title, text)} onClose={() => setMode("view")} />
      </li>
    );
  }

  return (
    <li className={`rounded-lg px-2 py-1 text-sm ${STATUS_STYLE[block.status]}`} style={style}>
      <div className="flex items-start gap-2">
        {time}
        <span className="min-w-0 flex-1">
          <span className="block font-medium">
            {block.title}
            {block.pinned && (
              <span className="ml-1 text-xs" title="Time set by you in the calendar – the planner plans around it">
                📌
              </span>
            )}
            {block.edited && (
              <span className="ml-1 text-xs font-normal text-accent-700 dark:text-accent-400" title="Written by you – the planner keeps it">
                ✎
              </span>
            )}
          </span>
          {!compact && block.reason && <span className="block whitespace-pre-line text-xs text-slate-500">{block.reason}</span>}
        </span>
        {(onStatus || onEdit) && (
          <span className="flex shrink-0 gap-1">
            {onEdit && (
              <Toggle active={false} label="Write what you will do" onClick={() => setMode("edit")}>
                <Pencil className="size-4" />
              </Toggle>
            )}
            {onStatus && (
              <>
                <Toggle active={block.status === "done"} label="Done" onClick={() => mark("done")}>
                  <Check className="size-4" />
                </Toggle>
                <Toggle active={block.status === "partial"} label="Partly"
                  onClick={() => (block.status === "partial" && mode !== "partial" ? mark("partial") : setMode(mode === "partial" ? "view" : "partial"))}
                >
                  <Minus className="size-4" />
                </Toggle>
                <Toggle active={block.status === "skipped"} label="Skipped" onClick={() => mark("skipped")}>
                  <X className="size-4" />
                </Toggle>
              </>
            )}
          </span>
        )}
      </div>
      {mode === "partial" && onStatus && (
        <PartialForm
          block={block}
          onSave={(minutes) => {
            onStatus(block, "partial", minutes);
            setMode("view");
          }}
          onClose={() => setMode("view")}
        />
      )}
    </li>
  );
}

/** The owner's own plan for a block: the goal stays in front of the title, the rest is theirs. */
function EditForm({
  block,
  time,
  onSave,
  onClose,
}: {
  block: PlanBlock;
  time: ReactNode;
  onSave: (title: string, text: string) => Promise<unknown>;
  onClose: () => void;
}) {
  const [title, setTitle] = useState(ownTitle(block));
  const [text, setText] = useState(block.reason);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      await onSave(title, text);
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };
  return (
    <>
      <div className="flex items-center gap-2">
        {time}
        {block.goal && <span className="shrink-0 font-medium">{block.goal}:</span>}
        <input
          className={`${inputClass} min-w-0 flex-1`}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && save()}
          aria-label="Title"
          placeholder={block.goal ? "What exactly? (optional)" : "Title"}
          autoFocus
        />
      </div>
      <textarea
        className={`${inputClass} w-full`}
        rows={Math.max(3, text.split("\n").length)}
        value={text}
        onChange={(e) => setText(e.target.value)}
        aria-label="Notes"
        placeholder="Your plan for this block – shown as notes in your calendar"
      />
      <div className="flex items-center gap-2">
        <Button variant="primary" size="sm" onClick={save} loading={saving}>
          Save
        </Button>
        <Button size="sm" onClick={onClose}>
          Cancel
        </Button>
        {error && <span className="text-xs text-red-600">{error}</span>}
      </div>
    </>
  );
}

function PartialForm({ block, onSave, onClose }: { block: PlanBlock; onSave: (minutes: number) => void; onClose: () => void }) {
  const [minutes, setMinutes] = useState(String(block.minutes_done ?? Math.round(block.minutes / 2)));
  const value = Math.max(0, Math.min(block.minutes, Number(minutes) || 0));
  return (
    <div className="mt-1 flex flex-wrap items-center gap-2 pl-26 text-xs">
      <input
        type="number"
        min={0}
        max={block.minutes}
        step={5}
        value={minutes}
        onChange={(e) => setMinutes(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && onSave(value)}
        aria-label="Minutes done"
        className={`${inputClass} w-20`}
        autoFocus
      />
      <span>of {block.minutes} min done</span>
      <Button variant="primary" size="sm" onClick={() => onSave(value)}>
        Save
      </Button>
      <Button size="sm" onClick={onClose}>
        Cancel
      </Button>
    </div>
  );
}

/** A small icon button that stays pressed while its state is the block's state. */
function Toggle({ active, label, onClick, children }: { active: boolean; label: string; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={active}
      title={label}
      onClick={onClick}
      className={`rounded-lg border p-1 transition-colors ${active ? "border-accent-600 bg-accent-600 text-white" : "border-slate-300 hover:bg-slate-100 dark:border-slate-600 dark:hover:bg-slate-800"}`}
    >
      {children}
    </button>
  );
}
