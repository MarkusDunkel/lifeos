import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { type BlockPatch, type DayView, goalsQuery, type PlanBlock } from "./api";
import { categoryHue, layoutDay, ownTitle, timeline } from "./format";
import { Button, Dialog, inputClass, Notice, selectClass } from "../../components/ui";

const PX_PER_MINUTE = 1.2;
const AXIS = "w-11 shrink-0";

/** One day drawn to scale: every block and appointment reaches from its start to its end, so
 * the height shows how long it takes. Entries that overlap stand side by side. A click on a
 * block opens it for editing (goal, time, the owner's title and text). */
export function DayGrid({ day, onEdit }: { day: DayView; onEdit: (block: PlanBlock, patch: BlockPatch) => Promise<unknown> }) {
  const [editing, setEditing] = useState<PlanBlock | null>(null);
  const items = timeline(day);
  const { start, end, placed } = layoutDay(items);
  const hours = Array.from({ length: (end - start) / 60 + 1 }, (_, i) => start / 60 + i);
  const y = (minute: number) => (minute - start) * PX_PER_MINUTE;

  return (
    <div className="space-y-1">
      {day.allDay.map((t) => (
        <div key={`all-${t}`} className="rounded-lg bg-slate-100 px-2 py-1 text-xs text-slate-600 dark:bg-slate-800 dark:text-slate-300">
          All day: {t}
        </div>
      ))}
      {items.length === 0 ? (
        <p className="text-sm text-slate-400">Nothing planned.</p>
      ) : (
        <div className="flex pt-2" style={{ height: y(end) + 16 }}>
          <div className={`relative ${AXIS}`}>
            {hours.map((h) => (
              <span key={h} className="absolute -translate-y-1/2 text-xs tabular-nums text-slate-400" style={{ top: y(h * 60) }}>
                {String(h).padStart(2, "0")}:00
              </span>
            ))}
          </div>
          <div className="relative min-w-0 flex-1">
            {hours.map((h) => (
              <div key={h} className="absolute inset-x-0 border-t border-slate-200 dark:border-slate-800" style={{ top: y(h * 60) }} />
            ))}
            {placed.map(({ item, from, to, column, columns }) => {
              const height = Math.max((to - from) * PX_PER_MINUTE - 2, 16);
              const box = {
                top: y(from) + 1,
                height,
                left: `calc(${(column / columns) * 100}% + 1px)`,
                width: `calc(${100 / columns}% - 2px)`,
              };
              const time = `${item.start}–${item.end}`;
              if (item.kind === "appointment") {
                return (
                  <div
                    key={`a-${item.start}-${item.appointment.title}`}
                    className="absolute overflow-hidden rounded-lg border border-slate-200 bg-slate-50 px-2 text-xs text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"
                    style={box}
                    title={`${time} ${item.appointment.title} (${item.appointment.calendar})`}
                  >
                    <Line time={time} title={item.appointment.title} tight={height < 30} />
                  </div>
                );
              }
              const block = item.block;
              const hue = categoryHue(block.category);
              return (
                <button
                  key={block.id}
                  type="button"
                  onClick={() => setEditing(block)}
                  title={`${time} ${block.title} – click to edit`}
                  className="absolute flex flex-col items-stretch justify-start overflow-hidden rounded-lg bg-white px-2 text-left text-xs transition-shadow hover:shadow-md focus-visible:ring-2 focus-visible:ring-accent-500 dark:bg-slate-900"
                  style={{
                    ...box,
                    // the tint lies on an opaque ground, so the hour lines do not show through
                    backgroundImage: `linear-gradient(hsl(${hue} 70% 50% / 0.16), hsl(${hue} 70% 50% / 0.16))`,
                    borderLeft: `3px solid hsl(${hue} 65% 45%)`,
                  }}
                >
                  <Line
                    time={time}
                    title={block.title}
                    tight={height < 30}
                    marks={`${block.pinned ? " 📌" : ""}${block.edited ? " ✎" : ""}`}
                  />
                  {height >= 44 && block.reason && (
                    <span className="block whitespace-pre-line text-slate-600 dark:text-slate-300">{block.reason}</span>
                  )}
                </button>
              );
            })}
          </div>
        </div>
      )}
      {editing && (
        <BlockDialog
          block={editing}
          onClose={() => setEditing(null)}
          onSave={(patch) => onEdit(editing, patch).then(() => setEditing(null))}
        />
      )}
    </div>
  );
}

/** Time and title of an entry; in a low box both share one line. */
function Line({ time, title, tight, marks = "" }: { time: string; title: string; tight: boolean; marks?: string }) {
  return (
    <span className={`flex gap-2 ${tight ? "leading-4" : "pt-1"}`}>
      <span className="shrink-0 tabular-nums opacity-70">{time}</span>
      <span className="min-w-0 truncate text-sm font-medium leading-4">
        {title}
        {marks}
      </span>
    </span>
  );
}

function BlockDialog({ block, onSave, onClose }: { block: PlanBlock; onSave: (patch: BlockPatch) => Promise<unknown>; onClose: () => void }) {
  const goals = useQuery(goalsQuery);
  const [goal, setGoal] = useState(block.goal);
  const [start, setStart] = useState(block.start);
  const [end, setEnd] = useState(block.end);
  const [title, setTitle] = useState(ownTitle(block));
  const [text, setText] = useState(block.reason);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // every goal a block can belong to; a group is only the sum of its goals
  const names = [...new Set([...(goals.data?.goals ?? []).filter((g) => !g.isGroup).map((g) => g.name), block.goal])].filter(Boolean);
  const valid = start < end;

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      // the text is only sent when it was changed here, so a list the planner filled in
      // can be replaced by the one of the new goal
      await onSave({ goal, start, end, title, ...(text !== block.reason ? { description: text } : {}) });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setSaving(false);
    }
  };

  return (
    <Dialog title="Edit block" onClose={onClose}>
      <div className="grid grid-cols-2 gap-3 text-sm">
        <label className="col-span-2 block">
          <span className="text-slate-500">Goal</span>
          <select className={`${selectClass} mt-1 w-full`} value={goal} onChange={(e) => setGoal(e.target.value)}>
            {names.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
            <option value="">Pause</option>
          </select>
        </label>
        <label className="block">
          <span className="text-slate-500">Start</span>
          <input type="time" step={300} className={`${inputClass} mt-1 w-full`} value={start} onChange={(e) => setStart(e.target.value)} />
        </label>
        <label className="block">
          <span className="text-slate-500">End</span>
          <input type="time" step={300} className={`${inputClass} mt-1 w-full`} value={end} onChange={(e) => setEnd(e.target.value)} />
        </label>
        <label className="col-span-2 block">
          <span className="text-slate-500">What exactly? (shown after the goal in the title)</span>
          <input className={`${inputClass} mt-1 w-full`} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="optional" autoFocus />
        </label>
        <label className="col-span-2 block">
          <span className="text-slate-500">Your plan for this block (notes in your calendar)</span>
          <textarea
            className={`${inputClass} mt-1 w-full`}
            rows={Math.min(10, Math.max(4, text.split("\n").length))}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </label>
      </div>
      {(goal !== block.goal || start !== block.start || end !== block.end) && (
        <p className="text-xs text-slate-500">
          A new time or goal is fixed (📌). The planner rebalances the rest of the week a few minutes after your last
          change; overlaps stay as you set them.
        </p>
      )}
      {!valid && <Notice tone="warn">The block must end after it starts.</Notice>}
      {error && <Notice tone="error">{error}</Notice>}
      <div className="flex justify-end gap-2">
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" onClick={save} loading={saving} disabled={!valid}>
          Save
        </Button>
      </div>
    </Dialog>
  );
}
