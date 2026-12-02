import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";
import { editBlock, type Goal, setBlockStatus, weekQuery } from "./api";
import { addDays, amountText, categoryHue, dayLabel, isoDay, progress } from "./format";
import { PlannerCard } from "./PlannerCard";
import { PlannerNote } from "./PlannerNote";
import { Timeline } from "./Timeline";
import { Card, IconButton, Notice, SectionTitle } from "../../components/ui";

/** Seven days at a glance and how far each weekly goal is. */
export function WeekTab() {
  const today = isoDay(new Date());
  const [start, setStart] = useState<string | undefined>(undefined);
  const week = useQuery(weekQuery(start));
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["planning"] });
  const w = week.data;
  const go = (days: number) => w && setStart(addDays(w.start, days));
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <IconButton icon={ChevronLeft} label="Previous week" onClick={() => go(-7)} />
        <span className="text-sm font-medium">{w ? `Week of ${dayLabel(w.start, today)}` : "…"}</span>
        <IconButton icon={ChevronRight} label="Next week" onClick={() => go(7)} />
        {start && (
          <button className="text-sm text-accent-700 underline" onClick={() => setStart(undefined)}>
            this week
          </button>
        )}
      </div>
      <PlannerCard />
      {!!w?.goals.length && (
        <GoalBars
          goals={w.goals}
          title={
            w.days.some((d) => d.date === today)
              ? "This week"
              : w.days[6].date < today
                ? `Week of ${dayLabel(w.start, today)} – how far the goals got`
                : `Week of ${dayLabel(w.start, today)}`
          }
        />
      )}
      {week.error && <Notice tone="error">{week.error.message}</Notice>}
      <div className="space-y-3">
        {w?.days.map((day) => (
          <Card key={day.date} className={day.date === today ? "border-accent-600 dark:border-accent-500" : ""}>
            <h3 className="text-sm font-semibold">{dayLabel(day.date, today)}</h3>
            <PlannerNote day={day.date} thread={day.thread} readOnly={day.date < today} />
            <Timeline
              day={day}
              // what is over (or today) can be checked off here, so the bars above follow
              onStatus={
                day.date <= today
                  ? (block, status, minutes) => setBlockStatus(block.id, status, minutes).finally(refresh)
                  : undefined
              }
              onEdit={(block, title, text) => editBlock(block.id, { title, description: text }).then(refresh)}
            />
          </Card>
        ))}
      </div>
    </div>
  );
}

export function GoalBars({ goals, title = "This week" }: { goals: Goal[]; title?: string }) {
  return (
    <Card>
      <SectionTitle
        hint="The dark part is what you checked off (done or partly); the light part is what the plan still holds. A past block you did not check off counts as not done and is planned again."
        actions={
          <span className="flex items-center gap-3 text-xs text-slate-500">
            <span className="flex items-center gap-1">
              <span className="inline-block h-2 w-4 rounded bg-slate-500" /> checked off
            </span>
            <span className="flex items-center gap-1">
              <span className="inline-block h-2 w-4 rounded bg-slate-500/30" /> still planned
            </span>
          </span>
        }
      >
        {title}
      </SectionTitle>
      <ul className="space-y-2">
        {goals.map((g) => {
          const p = progress(g);
          const hue = categoryHue(g.category);
          return (
            <li key={g.name} className={`text-sm ${g.group && !g.isGroup && goals.some((x) => x.isGroup && x.name === g.group) ? "ml-4 border-l-2 border-slate-200 pl-3 dark:border-slate-700" : ""}`}>
              <div className="flex justify-between gap-2">
                <span className={g.isGroup ? "font-semibold" : "font-medium"}>{g.name}</span>
                <span className="tabular-nums text-slate-500">
                  {amountText(g.done, g.targetUnit)} done · {amountText(g.planned, g.targetUnit)} planned /{" "}
                  {amountText(g.target, g.targetUnit)}
                  {g.auto && " (auto)"}
                  {g.unit === "percent" && g.amount !== null && ` (${g.amount} %)`}
                </span>
              </div>
              <div
                className="relative mt-1 h-2 overflow-hidden rounded bg-slate-100 dark:bg-slate-800"
                role="meter"
                aria-valuemin={0}
                aria-valuemax={g.target}
                aria-valuenow={g.done}
                aria-label={`${g.name} progress`}
              >
                <div className="absolute inset-y-0 left-0" style={{ width: `${p.planned * 100}%`, background: `hsl(${hue} 65% 45% / 0.3)` }} />
                <div className="absolute inset-y-0 left-0" style={{ width: `${p.done * 100}%`, background: `hsl(${hue} 65% 45%)` }} />
              </div>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}
