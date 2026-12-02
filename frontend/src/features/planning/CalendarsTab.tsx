import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarDays, RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import {
  type CalendarInput,
  calendarStatusQuery,
  connectGoogle,
  disconnectGoogle,
  googleCalendarsQuery,
  saveInputs,
  syncCalendars,
} from "./api";
import { Button, Card, inputClass, Loading, Notice, QueryState, SectionTitle } from "../../components/ui";

/** Connect Google, pick the input calendars and mirror them into the LifeOS calendar. */
export function CalendarsTab({ notice }: { notice?: string }) {
  const queryClient = useQueryClient();
  const status = useQuery(calendarStatusQuery);
  const s = status.data;
  const calendars = useQuery({ ...googleCalendarsQuery, enabled: !!s?.connected });
  const [chosen, setChosen] = useState<CalendarInput[] | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["calendar"] });

  useEffect(() => {
    if (calendars.data && chosen === null) {
      setChosen(calendars.data.filter((c) => c.input).map((c) => ({ id: c.id, label: c.label ?? c.name })));
    }
  }, [calendars.data, chosen]);

  const connect = useMutation({
    mutationFn: connectGoogle,
    onSuccess: ({ url }) => {
      window.location.href = url;
    },
  });
  const sync = useMutation({ mutationFn: syncCalendars, onSettled: refresh });
  const save = useMutation({
    mutationFn: (inputs: CalendarInput[]) => saveInputs(inputs).then(() => syncCalendars()),
    onSettled: refresh,
  });

  const toggle = (id: string, name: string) =>
    setChosen((cur) => {
      const list = cur ?? [];
      return list.some((c) => c.id === id) ? list.filter((c) => c.id !== id) : [...list, { id, label: name }];
    });

  const last = s?.last;
  return (
    <Card className="space-y-4">
      <SectionTitle hint='LifeOS reads your input calendars and mirrors every appointment into its own calendar "LifeOS", together with the blocks the planner adds. Show only "LifeOS" on your phone. LifeOS cannot write to any other calendar.'>
        <span className="flex items-center gap-2">
          <CalendarDays className="size-5 text-accent-600" /> Calendars (Google)
        </span>
      </SectionTitle>
      {notice && <Notice tone={notice.startsWith("error") ? "error" : "ok"}>Google: {notice}</Notice>}
      {!s ? (
        <QueryState query={status} />
      ) : !s.configured ? (
        <Notice tone="warn">Not set up. Add {s.missing.join(", ")} to the deployment's .env.</Notice>
      ) : !s.connected ? (
        <Button variant="primary" onClick={() => connect.mutate()} loading={connect.isPending}>
          Connect Google account
        </Button>
      ) : (
        <>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            <dt className="text-slate-500">Account</dt>
            <dd>{s.account || "connected"}</dd>
            <dt className="text-slate-500">Last sync</dt>
            <dd>
              {last
                ? `${new Date(last.at).toLocaleString()} · ${last.events} events from ${last.inputs} calendar(s), mirrors +${last.created} ~${last.updated} −${last.deleted}`
                : "never"}
            </dd>
          </dl>
          {last?.errors.length ? (
            <Notice tone="error">
              <ul className="list-disc pl-4">
                {last.errors.map((e) => (
                  <li key={e}>{e}</li>
                ))}
              </ul>
            </Notice>
          ) : null}

          <div>
            <h3 className="mb-2 text-sm font-medium">Input calendars</h3>
            {calendars.isLoading && <Loading />}
            {calendars.error && <Notice tone="error">{calendars.error.message}</Notice>}
            <ul className="space-y-1">
              {calendars.data
                ?.filter((c) => !c.target)
                .map((c) => {
                  const pick = chosen?.find((x) => x.id === c.id);
                  return (
                    <li key={c.id} className="flex items-center gap-2 text-sm">
                      <input type="checkbox" checked={!!pick} onChange={() => toggle(c.id, c.name)} />
                      <span className="size-3 shrink-0 rounded-full" style={{ background: c.color ?? "#999" }} />
                      <span className="min-w-0 flex-1 truncate">{c.name}</span>
                      {pick && (
                        <input
                          className={`${inputClass} w-32 px-2 py-0.5 text-xs`}
                          value={pick.label}
                          title="Label shown on mirrored events"
                          onChange={(e) =>
                            setChosen((cur) =>
                              (cur ?? []).map((x) => (x.id === c.id ? { ...x, label: e.target.value } : x)),
                            )
                          }
                        />
                      )}
                    </li>
                  );
                })}
            </ul>
          </div>

          <div className="flex flex-wrap gap-2">
            <Button variant="primary" onClick={() => chosen && save.mutate(chosen)} loading={save.isPending} disabled={!chosen}>
              Save selection
            </Button>
            <Button icon={RefreshCw} spinIcon onClick={() => sync.mutate()} loading={sync.isPending}>
              Sync now
            </Button>
            <Button
              variant="danger"
              onClick={async () => {
                if (!window.confirm("Disconnect Google? The LifeOS calendar stays in your account.")) return;
                await disconnectGoogle();
                await refresh();
              }}
            >
              Disconnect
            </Button>
          </div>
          {(save.error || sync.error) && <Notice tone="error">{(save.error ?? sync.error)?.message}</Notice>}
        </>
      )}
    </Card>
  );
}
