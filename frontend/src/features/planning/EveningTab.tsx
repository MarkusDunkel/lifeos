import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dayQuery, editBlock, setBlockStatus, weekQuery } from "./api";
import { DayGrid } from "./DayGrid";
import { addDays, dayLabel, isoDay } from "./format";
import { JournalCard } from "./JournalCard";
import { PlannerCard } from "./PlannerCard";
import { PlannerNote } from "./PlannerNote";
import { Timeline } from "./Timeline";
import { GoalBars } from "./WeekTab";
import { Card, QueryState, SectionTitle } from "../../components/ui";

/** The evening screen: check off today, say what you will do tomorrow, write the journal. */
export function EveningTab() {
  const today = isoDay(new Date());
  // the week's progress: reloads with every check-off below
  const week = useQuery(weekQuery());
  return (
    <div className="space-y-4">
      <PlannerCard />
      {!!week.data?.goals.length && <GoalBars goals={week.data.goals} />}
      <div className="grid gap-4 lg:grid-cols-2">
        <TodayCard day={today} />
        <NextDayCard day={addDays(today, 1)} today={today} />
      </div>
      <JournalCard day={today} />
    </div>
  );
}

function useRefresh() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: ["planning"] });
}

function TodayCard({ day }: { day: string }) {
  const refresh = useRefresh();
  const data = useQuery(dayQuery(day));
  return (
    <Card>
      <SectionTitle hint="Only blocks you check off count as done. A second click takes a mark back.">Today – how did it go?</SectionTitle>
      {data.data ? (
        <>
          <PlannerNote day={day} thread={data.data.thread} />
          <Timeline
            day={data.data}
            onStatus={(block, status, minutes) => setBlockStatus(block.id, status, minutes).finally(refresh)}
          />
        </>
      ) : (
        <QueryState query={data} />
      )}
    </Card>
  );
}

function NextDayCard({ day, today }: { day: string; today: string }) {
  const refresh = useRefresh();
  const data = useQuery(dayQuery(day));
  return (
    <Card>
      <SectionTitle hint="Each block is as tall as it is long. Click one to write what you will do in it, or to change its time or goal; it goes to your calendar right away.">
        {dayLabel(day, today)} – what will you do?
      </SectionTitle>
      {data.data ? (
        <>
          <PlannerNote day={day} thread={data.data.thread} />
          <DayGrid day={data.data} onEdit={(block, patch) => editBlock(block.id, patch).then(refresh)} />
        </>
      ) : (
        <QueryState query={data} />
      )}
    </Card>
  );
}
