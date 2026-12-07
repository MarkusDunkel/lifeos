import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ExternalLink, FileText, RefreshCw, Wrench } from "lucide-react";
import type { ReactNode } from "react";
import { Badge, Button, Notice, QueryState, SectionTitle } from "../../components/ui";
import { formatAgo } from "../../lib/time";
import { contractQuery, listingQuery, requestRepair } from "./api";
import type { Check, ContractView, FieldSpec, ListRow, Repair } from "./api";
import { deadlineText, FAULT_LABEL, isReference, STATUS_STYLE } from "./status";

/** Every running application with its state of one contract, broken ones first. */
export function ContractList({ contract, onOpen }: { contract: string; onOpen: (ticket: number) => void }) {
  const query = useQuery(listingQuery(contract));
  if (!query.data) return <QueryState query={query} what="the applications" />;
  const rows = query.data.items;
  if (!rows.length) return <p className="text-sm text-slate-500">No application is under way.</p>;
  return (
    <ul className="space-y-2">
      {rows.map((row) => (
        <li key={row.ticket}>
          <Row row={row} onOpen={() => onOpen(row.ticket)} />
        </li>
      ))}
    </ul>
  );
}

function Row({ row, onOpen }: { row: ListRow; onOpen: () => void }) {
  const style = STATUS_STYLE[row.status];
  return (
    <button
      type="button"
      onClick={onOpen}
      className={`w-full rounded-lg border p-3 text-left text-sm transition hover:shadow-sm ${style.box}`}
    >
      <div className="flex items-center gap-2">
        <span className={`size-2.5 shrink-0 rounded-full ${style.dot}`} />
        <span className="min-w-0 flex-1 truncate font-medium">{row.company || `Ticket #${row.ticket}`}</span>
        <span className="shrink-0 text-xs text-slate-500">#{row.ticket}</span>
      </div>
      <div className="mt-0.5 truncate text-xs text-slate-500">
        {row.position}
        {row.boardStatus && ` · ${row.boardStatus}`}
      </div>
      {row.run != null && <div className="mt-0.5 text-xs text-slate-400">newest run of the circle: {row.run}</div>}
      {(row.reason || row.note || row.deadline) && (
        <div className={`mt-1 text-xs ${style.text}`}>
          {row.reason || row.note}
          {row.deadline && ` (${deadlineText(row.deadline)})`}
        </div>
      )}
    </button>
  );
}

/** One contract of one application: how it stands, why, and where to start a repair. */
export function ContractDetails({
  contract,
  ticket,
  run,
  step,
  onBack,
  backLabel = "All applications",
  onRun,
}: {
  contract: string;
  ticket: number;
  run?: number;
  step?: number;
  onBack?: () => void;
  backLabel?: string;
  /** Open a run of the circle (offered at contracts that name one). */
  onRun?: (run: number) => void;
}) {
  const query = useQuery(contractQuery(contract, ticket, run, step));
  if (!query.data) return <QueryState query={query} what="the contract" />;
  return <Details view={query.data} onBack={onBack} backLabel={backLabel} onRun={onRun} frozen={step !== undefined} />;
}

function Details({
  view,
  onBack,
  backLabel,
  onRun,
  frozen,
}: {
  view: ContractView;
  onBack?: () => void;
  backLabel: string;
  onRun?: (run: number) => void;
  frozen: boolean;
}) {
  const { subject, state, type } = view;
  const run = typeof state.fields.run === "number" ? state.fields.run : null;
  const style = STATUS_STYLE[state.status];
  return (
    <div className="space-y-4">
      {onBack && (
        <Button icon={ArrowLeft} variant="ghost" size="sm" onClick={onBack}>
          {backLabel}
        </Button>
      )}
      <div>
        <div className="text-xs font-medium tracking-wide text-slate-400 uppercase">
          {type.id.length <= 2 ? `${type.id} · ` : ""}
          {type.label}
        </div>
        <h2 className="text-lg font-semibold">{subject.company || `Ticket #${subject.ticket}`}</h2>
        <div className="text-sm text-slate-500">{subject.position}</div>
        <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
          {subject.url ? (
            <a href={subject.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 underline">
              Ticket #{subject.ticket} <ExternalLink className="size-3" />
            </a>
          ) : (
            <span>Ticket #{subject.ticket}</span>
          )}
          {subject.boardStatus && <Badge>{subject.boardStatus}</Badge>}
        </div>
      </div>

      <p className="text-xs text-slate-500">
        From <b className="font-medium">{type.sender}</b> to <b className="font-medium">{type.receiver}</b>
        {type.deadlineMinutes ? ` · deadline ${type.deadlineMinutes} min` : ""}
      </p>

      <div className={`space-y-1 rounded-lg border p-3 text-sm ${style.box}`}>
        <div className={`font-medium ${style.text}`}>
          {style.label}
          {state.fault && ` · ${FAULT_LABEL[state.fault].title}`}
        </div>
        {state.reason && <div className="break-words">{state.reason}</div>}
        {state.fault && <div className="text-xs text-slate-500">{FAULT_LABEL[state.fault].meaning}</div>}
        {state.note && <div className="text-xs text-slate-500">{state.note}</div>}
        {state.deadline && <div className="text-xs text-slate-500">Deadline: {deadlineText(state.deadline)}</div>}
        {state.error && (
          <pre className="mt-1 max-h-40 overflow-auto rounded bg-white/70 p-2 text-xs whitespace-pre-wrap dark:bg-black/30">
            {state.error}
          </pre>
        )}
        {state.at && (
          <div className="text-xs text-slate-400">
            Written {formatAgo(state.at)}
            {state.step != null && ` · step ${state.step}`}
            {state.run != null && ` of run ${state.run}`}
          </div>
        )}
        {!state.at && <div className="text-xs text-slate-400">Nothing was written yet{frozen ? " at this step" : ""}.</div>}
      </div>

      {state.repair && !frozen && <RepairButton view={view} />}
      {onRun && run !== null && (
        <Button icon={RefreshCw} size="sm" onClick={() => onRun(run)}>
          Open run {run} of the circle
        </Button>
      )}

      <div className="grid grid-cols-2 gap-2">
        <CheckBox title="Written" who={type.sender} check={state.written} />
        <CheckBox title="Read" who={type.receiver} check={state.read} />
      </div>

      <section>
        <SectionTitle>Fields</SectionTitle>
        <dl className="divide-y divide-slate-100 text-sm dark:divide-slate-800">
          {type.fields.map((spec) => (
            <Field key={spec.key} spec={spec} value={state.fields[spec.key]} missing={state.missing.includes(spec.key)} />
          ))}
        </dl>
      </section>

      {view.history.length > 0 && (
        <section>
          <SectionTitle>What happened</SectionTitle>
          <ol className="space-y-1.5 text-sm">
            {view.history.map((h, i) => (
              <li key={`${h.at}-${i}`} className="flex items-start gap-2">
                <span className={`mt-1.5 size-2 shrink-0 rounded-full ${STATUS_STYLE[h.status].dot.replace(" animate-pulse", "")}`} />
                <span className="min-w-0 flex-1">
                  <span className="font-medium">{STATUS_STYLE[h.status].label}</span>
                  {(h.reason || h.note) && <span className="text-slate-500"> · {h.reason || h.note}</span>}
                </span>
                <span className="shrink-0 text-xs text-slate-400" title={h.at}>
                  {formatAgo(h.at)}
                </span>
              </li>
            ))}
          </ol>
        </section>
      )}

      {view.repairs.length > 0 && (
        <section>
          <SectionTitle>Repairs</SectionTitle>
          <ul className="space-y-1.5 text-sm">
            {view.repairs.map((r) => (
              <RepairLine key={r.id} repair={r} />
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function RepairButton({ view }: { view: ContractView }) {
  const client = useQueryClient();
  const { state } = view;
  const repair = useMutation({
    mutationFn: () => requestRepair({ action: state.repair, ticket: state.ticket, run: state.run ?? undefined }),
    onSettled: () => client.invalidateQueries({ queryKey: ["room"] }),
  });
  const waiting = view.repairs.some((r) => r.state === "pending" && r.action === state.repair);
  return (
    <div className="space-y-1.5">
      <Button icon={Wrench} variant="primary" onClick={() => repair.mutate()} loading={repair.isPending} disabled={waiting}>
        {state.repairLabel || "Repair"}
      </Button>
      <p className="text-xs text-slate-500">
        {waiting ? "Asked for; the worker takes it at its next round." : "The entry point for this fault. It starts exactly here, nothing else is redone."}
      </p>
      {repair.error && <Notice tone="error">{repair.error.message}</Notice>}
    </div>
  );
}

function RepairLine({ repair }: { repair: Repair }) {
  const tone = repair.state === "done" ? "ok" : repair.state === "failed" ? "error" : "warn";
  return (
    <li>
      <div className="flex items-center gap-2">
        <Badge tone={tone}>{repair.state}</Badge>
        <span className="min-w-0 flex-1 truncate">{repair.label}</span>
        <span className="shrink-0 text-xs text-slate-400">
          {repair.by} · {formatAgo(repair.at)}
        </span>
      </div>
      {repair.result && <div className="mt-0.5 text-xs break-words text-slate-500">{repair.result}</div>}
    </li>
  );
}

function CheckBox({ title, who, check }: { title: string; who: string; check: Check }) {
  const style = STATUS_STYLE[check.status];
  return (
    <div className={`rounded-lg border p-2.5 text-sm ${style.box}`}>
      <div className="flex items-center gap-1.5">
        <span className={`size-2 rounded-full ${style.dot}`} />
        <span className="font-medium">{title}</span>
      </div>
      <div className="mt-0.5 text-xs text-slate-500">{who}</div>
      {check.reason && <div className={`mt-1 text-xs ${style.text}`}>{check.reason}</div>}
    </div>
  );
}

function Field({ spec, value, missing }: { spec: FieldSpec; value: unknown; missing: boolean }) {
  return (
    <div className="grid grid-cols-[8rem_1fr] gap-2 py-2">
      <dt className="text-slate-500">
        {spec.label}
        {!spec.required && <span className="block text-xs text-slate-400">optional</span>}
      </dt>
      <dd className="min-w-0 break-words">{missing ? <Badge tone="error">missing</Badge> : <Value value={value} />}</dd>
    </div>
  );
}

/** A field's content. Contracts hold no texts, only facts and references to documents. */
function Value({ value }: { value: unknown }): ReactNode {
  if (value === null || value === undefined || value === "") return <span className="text-slate-400">–</span>;
  if (Array.isArray(value)) {
    if (!value.length) return <span className="text-slate-400">none</span>;
    return (
      <ul className="space-y-1">
        {value.map((entry, i) => (
          <li key={i}>
            <Value value={entry} />
          </li>
        ))}
      </ul>
    );
  }
  if (isReference(value)) {
    return (
      <span className="inline-flex items-start gap-1.5">
        <FileText className="mt-0.5 size-3.5 shrink-0 text-slate-400" />
        <span>
          <span className="break-all">{value.path}</span>
          <span className="block text-xs text-slate-400">
            {value.store ?? "vault"}
            {value.rev ? ` · state ${value.rev}` : " · not found"}
          </span>
        </span>
      </span>
    );
  }
  if (typeof value === "object") {
    const entry = value as Record<string, unknown>;
    if (typeof entry.n === "number" && typeof entry.text === "string") {
      return (
        <span>
          <span className="mr-1.5 font-medium text-slate-500">{entry.n}.</span>
          {entry.text}
          {typeof entry.agent === "string" && entry.agent && <Badge className="ml-1.5">{entry.agent}</Badge>}
        </span>
      );
    }
    if (typeof entry.number === "number") {
      return (
        <span>
          #{entry.number}
          {typeof entry.status === "string" && entry.status && ` · ${entry.status}`}
        </span>
      );
    }
    const shown = Object.entries(entry).filter(([, v]) => v !== null && v !== undefined && v !== "" && !(Array.isArray(v) && !v.length));
    if (!shown.length) return <span className="text-slate-400">–</span>;
    return (
      <dl className="space-y-0.5 text-xs">
        {shown.map(([key, v]) => (
          <div key={key} className="flex gap-1.5">
            <dt className="shrink-0 text-slate-400">{key.replace(/_/g, " ")}:</dt>
            <dd className="min-w-0 break-words">
              <Value value={v} />
            </dd>
          </div>
        ))}
      </dl>
    );
  }
  return <span>{String(value)}</span>;
}
