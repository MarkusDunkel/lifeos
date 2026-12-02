import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dayQuery, editBlock, setBlockStatus } from "./api";
import { addDays, dayLabel, isoDay } from "./format";
import { JournalCard } from "./JournalCard";
import { PlannerCard } from "./PlannerCard";
import { PlannerNote } from "./PlannerNote";
import { Timeline } from "./Timeline";
import { Card, QueryState, SectionTitle } from "../../components/ui";

/** The evening screen: check off today, say what you will do tomorrow, write the journal. */
export function EveningTab() {
  const today = isoDay(new Date());
  return (
    <div className="space-y-4">
      <PlannerCard />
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
      <SectionTitle hint="Unmarked blocks count as done.">Today – how did it go?</SectionTitle>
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
      <SectionTitle hint="The planner only sets the goal and the time of a block. Press ✎ to write what you will do in it; it goes to your calendar right away and the planner keeps it.">
        {dayLabel(day, today)} – what will you do?
      </SectionTitle>
      {data.data ? (
        <>
          <PlannerNote day={day} thread={data.data.thread} />
          <Timeline day={data.data} onEdit={(block, title, text) => editBlock(block.id, title, text).then(refresh)} />
        </>
      ) : (
        <QueryState query={data} />
      )}
    </Card>
  );
}
