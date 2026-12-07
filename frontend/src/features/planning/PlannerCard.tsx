import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import { calendarStatusQuery, plannerStatusQuery, replan } from "./api";
import { Button, Card, Notice, SectionTitle } from "../../components/ui";
import { plannerOff } from "./format";

/** What the planner last did and why, whether it is running, and the "Plan again" button. */
export function PlannerCard() {
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["planning"] });
  const status = useQuery({
    ...plannerStatusQuery,
    // while something is queued or running, look again regularly
    refetchInterval: (q) => {
      const d = q.state.data;
      return d && (d.running || (d.queue.length && !d.limitReached)) ? 10_000 : false;
    },
  });
  const s = status.data;
  const calendar = useQuery(calendarStatusQuery).data;
  // no agents/calendar-planner.md: the planner is off, there is no limit to reach
  const off = plannerOff(s);
  const waiting = !!s?.queue.length;
  const blocked = waiting && !!s?.limitReached && !s?.running;
  const busy = !!s?.running || (waiting && !blocked);
  const [wasBusy, setWasBusy] = useState(false);
  useEffect(() => {
    if (wasBusy && !busy) refresh();
    setWasBusy(busy);
  }, [busy]); // eslint-disable-line react-hooks/exhaustive-deps
  const again = useMutation({ mutationFn: replan, onSettled: refresh });
  const last = s?.runs[0];
  return (
    <Card>
      <SectionTitle
        actions={
          <Button
            icon={RefreshCw}
            spinIcon
            loading={busy}
            onClick={() => again.mutate()}
            disabled={again.isPending || !!s?.limitReached}
            title={off ? "The planner is off" : s?.limitReached ? "Daily limit reached – runs again tomorrow" : undefined}
          >
            {busy ? "Planning…" : "Plan again"}
          </Button>
        }
      >
        Planner
      </SectionTitle>
      {s?.running && (
        <p className="text-xs text-slate-500">
          Planning now ({s.running.reason}), started {new Date(s.running.since).toLocaleTimeString()} – usually 1–2
          minutes.
        </p>
      )}
      {!s?.running && waiting && !blocked && (
        <p className="text-xs text-slate-500">
          Waiting: {s?.queue.map((q) => q.reason).join(", ")} — the planner picks this up within a few minutes.
        </p>
      )}
      {!!s?.pendingNotes.length && !busy && (
        <Notice>
          {s.pendingNotes.length === 1 ? "1 note is" : `${s.pendingNotes.length} notes are`} not planned yet (
          {s.pendingNotes.join(", ")}) – press “Plan again”.
        </Notice>
      )}
      {calendar && !calendar.connected && (
        <Notice tone="warn">
          Not connected: the planner works on your Google calendar. Connect it on the Calendars tab.
        </Notice>
      )}
      {off && (
        <Notice>
          The planner is off: there is no <code>agents/calendar-planner.md</code> in the vault.
        </Notice>
      )}
      {s?.limitReached && !off && (
        <Notice tone="warn">
          Daily limit reached ({s.runsToday}/{s.dailyLimit} runs).{" "}
          {blocked
            ? `Waiting until tomorrow: ${s.queue.map((q) => q.reason).join(", ")}.`
            : "New changes are planned tomorrow."}{" "}
          The limit is <code>daily_limit</code> in agents/calendar-planner.md.
        </Notice>
      )}
      {s?.summary ? <p className="text-sm">{s.summary}</p> : <p className="text-sm text-slate-400">No plan yet.</p>}
      {!!s?.changes.length && (
        <ul className="list-disc pl-5 text-xs text-slate-500">
          {s.changes.map((c) => (
            <li key={c}>{c}</li>
          ))}
        </ul>
      )}
      {!!s?.rejected.length && (
        <details className="text-xs text-amber-600">
          <summary>{s.rejected.length} block(s) were rejected by the checks</summary>
          <ul className="list-disc pl-5">
            {s.rejected.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </details>
      )}
      {last && (
        <p className="text-xs text-slate-400">
          Last run {new Date(last.at).toLocaleString()} ({last.reason}, {last.seconds}s): {last.message}
        </p>
      )}
    </Card>
  );
}
