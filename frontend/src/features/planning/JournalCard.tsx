import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useState } from "react";
import { dayQuery, type JournalEntry, saveJournal } from "./api";
import { Button, Card, inputClass, SectionTitle } from "../../components/ui";

type Draft = Omit<JournalEntry, "date">;

const EMPTY: Draft = { mood: null, energy: null, complaints: [], good: "", bad: "", notes: "" };

/** The evening journal of one day: two scales, optional complaints and three short texts. */
export function JournalCard({ day }: { day: string }) {
  const queryClient = useQueryClient();
  const data = useQuery(dayQuery(day));
  const [entry, setEntry] = useState<Draft | null>(null);
  useEffect(() => {
    if (data.data && entry === null) {
      const { date: _, ...rest } = data.data.journal;
      setEntry(rest);
    }
  }, [data.data, entry]);
  const save = useMutation({
    mutationFn: () => saveJournal(day, entry ?? EMPTY),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["planning"] }),
  });
  const e = entry ?? EMPTY;
  const set = (patch: Partial<Draft>) => setEntry({ ...e, ...patch });
  // the list comes from the vault; complaints of older entries no longer in it stay selectable
  const complaints = [...new Set([...(data.data?.complaintOptions ?? []), ...e.complaints])];
  const toggle = (name: string) =>
    set({ complaints: e.complaints.includes(name) ? e.complaints.filter((c) => c !== name) : [...e.complaints, name] });

  return (
    <Card>
      <SectionTitle>Journal</SectionTitle>
      <div className="space-y-2">
        <Row label="Mood">
          <Scale label="Mood" value={e.mood} onChange={(mood) => set({ mood })} />
        </Row>
        <Row label="Energy">
          <Scale label="Energy" value={e.energy} onChange={(energy) => set({ energy })} />
        </Row>
        {!!complaints.length && (
          <Row label="Complaints">
            {complaints.map((name) => (
              <Chip key={name} on={e.complaints.includes(name)} onClick={() => toggle(name)}>
                {name}
              </Chip>
            ))}
            <span className="text-xs text-slate-400">optional</span>
          </Row>
        )}
      </div>
      <TextArea label="What went well?" value={e.good} onChange={(good) => set({ good })} />
      <TextArea label="What did not?" value={e.bad} onChange={(bad) => set({ bad })} />
      <TextArea label="Notes (sport, body, anything)" value={e.notes} onChange={(notes) => set({ notes })} />
      <div className="flex items-center gap-3">
        <Button variant="primary" onClick={() => save.mutate()} loading={save.isPending} disabled={entry === null}>
          Save journal
        </Button>
        {save.isSuccess && <span className="text-sm text-emerald-600">Saved.</span>}
        {save.error && <span className="text-sm text-red-600">{save.error.message}</span>}
      </div>
    </Card>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
      <span className="w-24 shrink-0 text-slate-500">{label}</span>
      <div className="flex flex-wrap items-center gap-1">{children}</div>
    </div>
  );
}

function Chip({ on, onClick, label, children }: { on: boolean; onClick: () => void; label?: string; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      aria-label={label}
      onClick={onClick}
      className={`h-7 min-w-7 rounded-lg border px-2 text-xs transition-colors ${on ? "border-accent-600 bg-accent-600 text-white" : "border-slate-300 hover:bg-slate-100 dark:border-slate-600 dark:hover:bg-slate-800"}`}
    >
      {children}
    </button>
  );
}

/** 1 to 5; clicking the chosen value again clears it. */
function Scale({ label, value, onChange }: { label: string; value: number | null; onChange: (v: number | null) => void }) {
  return (
    <>
      {[1, 2, 3, 4, 5].map((v) => (
        <Chip key={v} on={value === v} label={`${label} ${v}`} onClick={() => onChange(value === v ? null : v)}>
          {v}
        </Chip>
      ))}
    </>
  );
}

function TextArea({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <label className="block text-sm">
      <span className="text-slate-500">{label}</span>
      <textarea value={value} onChange={(e) => onChange(e.target.value)} rows={2} className={`${inputClass} mt-1 w-full`} />
    </label>
  );
}
