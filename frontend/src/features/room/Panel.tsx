import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowLeft, BookOpen, Check, Circle, ExternalLink, FileText, Folder, Layers, RefreshCw, Wrench, X } from "lucide-react";
import { type ReactNode, useMemo } from "react";
import { Badge, Button, Notice, QueryState, SectionTitle } from "../../components/ui";
import { formatAgo } from "../../lib/time";
import { treeQuery } from "../knowledge/api";
import { flattenFiles } from "../knowledge/links";
import { MarkdownView } from "../knowledge/MarkdownView";
import { contractQuery, listingQuery, requestRepair } from "./api";
import type { ContractState, ContractView, ListRow, Repair, Status } from "./api";
import { ContractChip } from "./ContractChip";
import {
  accessGroups,
  accessHint,
  accessMore,
  blockDef,
  bySide,
  contractDef,
  contractsAt,
  deadlineSpan,
  definitionsQuery,
  docLink,
  faultLabel,
  faultMeaning,
  kindLabel,
  kindMeaning,
  knowledgePath,
  repairDoes,
  statusLabel,
} from "./definitions";
import type { AccessEntry, ContractDef, CriterionState, DocRef, FieldSpec, Vocabulary } from "./definitions";
import { deadlineText, isReference, STATUS_STYLE } from "./status";

/**
 * The one panel of the room. A contract and a block open the same way: what the vault says
 * about it (the file itself, with a link to it), and below that what is the case right now.
 */

// -- the text from the vault ------------------------------------------------------------------------

const linkClass = "inline-flex items-center gap-1 text-accent-600 underline dark:text-accent-400";

/** A link to a page of the knowledge hub. */
function KnowledgeLink({ path, children }: { path: string; children: ReactNode }) {
  return (
    <Link to="/knowledge/$" params={{ _splat: path }} className={linkClass}>
      {children}
    </Link>
  );
}

/** Where the definition lies and which state of it is shown, or why the starter version applies. */
function Source({ doc, problems, used }: { doc: DocRef; problems: string[]; used?: DocRef | null }) {
  const link = docLink(doc);
  const other = used && used.rev && used.rev !== doc.rev;
  return (
    <div className="space-y-1.5 text-xs text-slate-500">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {link ? (
          <KnowledgeLink path={link}>
            <BookOpen className="size-3.5" /> Open in Knowledge
          </KnowledgeLink>
        ) : (
          <Badge tone="warn">starter version</Badge>
        )}
        <span className="min-w-0 break-all">
          {doc.path}
          {doc.rev && ` · state ${doc.rev}`}
        </span>
      </div>
      {!link && !problems.length && <p>The vault has no file for this yet. The version built into the app applies.</p>}
      {problems.length > 0 && (
        <Notice tone="warn">
          The file in the vault cannot be used, so the starter version applies: {problems.join("; ")}
        </Notice>
      )}
      {other && (
        <p>
          This version was written under an earlier state of the definition ({used.rev}); the text below is the current one.
        </p>
      )}
    </div>
  );
}

/** The file as it is written in the vault, rendered like on the knowledge page. */
function VaultText({ body, doc, open = true, title }: { body: string; doc: DocRef; open?: boolean; title: string }) {
  const tree = useQuery(treeQuery);
  const files = useMemo(() => (tree.data ? flattenFiles(tree.data) : []), [tree.data]);
  if (!body.trim()) return null;
  return (
    <details open={open} className="rounded-lg border border-slate-200 dark:border-slate-800">
      <summary className="cursor-pointer px-3 py-2 text-sm font-medium select-none">{title}</summary>
      <div className="border-t border-slate-100 px-3 py-3 dark:border-slate-800">
        <MarkdownView content={body} path={docLink(doc) ?? ""} files={files} compact />
      </div>
    </details>
  );
}

function ContractHead({ def }: { def: ContractDef }) {
  const deadline = deadlineSpan(def.deadlineMinutes);
  return (
    <div className="space-y-2">
      <div>
        <div className="text-xs font-medium tracking-wide text-slate-400 uppercase">Contract {def.code}</div>
        <h2 className="text-lg font-semibold">{def.label}</h2>
        <div className="text-sm text-slate-500">
          {def.senderLabel} → {def.receiverLabel}
          {deadline && ` · deadline ${deadline}`}
        </div>
      </div>
      {def.summary && <p className="text-sm">{def.summary}</p>}
      {def.trigger && <p className="text-xs text-slate-500">{def.trigger}</p>}
      <Source doc={def.doc} problems={def.problems} />
    </div>
  );
}

// -- a contract: every application -----------------------------------------------------------------

/** A contract as the vault defines it, and every running application with its state of it. */
export function ContractList({ contract, onOpen }: { contract: string; onOpen: (ticket: number) => void }) {
  const defs = useQuery(definitionsQuery);
  const query = useQuery(listingQuery(contract));
  const def = contractDef(defs.data, contract);
  const rows = query.data?.items;
  const daily = def?.subject === "day";
  return (
    <div className="space-y-4">
      {def ? <ContractHead def={def} /> : <QueryState query={defs} what="the definition" />}
      <section className="space-y-2">
        <SectionTitle hint={daily ? "One state per day: the newest days, newest first." : undefined}>{daily ? "Days" : "Applications"}</SectionTitle>
        {!rows ? (
          <QueryState query={query} what={daily ? "the days" : "the applications"} />
        ) : !rows.length ? (
          <p className="text-sm text-slate-500">{daily ? "No day was checked yet." : "No application is under way."}</p>
        ) : (
          <ul className="space-y-2">
            {rows.map((row) => (
              <li key={row.ticket}>
                <Row row={row} vocabulary={defs.data?.vocabulary} onOpen={() => onOpen(row.ticket)} />
              </li>
            ))}
          </ul>
        )}
      </section>
      {def && (
        <>
          <section className="space-y-2">
            <SectionTitle hint="What has to hold for this contract to be green.">Criteria</SectionTitle>
            <DefinedCriteria def={def} />
          </section>
          <VaultText body={def.body} doc={def.doc} title="The contract as written in the vault" />
        </>
      )}
    </div>
  );
}

function Row({ row, vocabulary, onOpen }: { row: ListRow; vocabulary: Vocabulary | undefined; onOpen: () => void }) {
  const style = STATUS_STYLE[row.status];
  return (
    <button type="button" onClick={onOpen} className={`w-full rounded-lg border p-3 text-left text-sm transition hover:shadow-sm ${style.box}`}>
      <div className="flex items-center gap-2">
        <span className={`size-2.5 shrink-0 rounded-full ${style.dot}`} title={statusLabel(vocabulary, row.status)} />
        <span className="min-w-0 flex-1 truncate font-medium">{row.day ? dayLabel(row.day) : row.company || `Ticket #${row.ticket}`}</span>
        {!row.day && <span className="shrink-0 text-xs text-slate-500">#{row.ticket}</span>}
      </div>
      {!row.day && (
        <div className="mt-0.5 truncate text-xs text-slate-500">
          {row.position}
          {row.boardStatus && ` · ${row.boardStatus}`}
        </div>
      )}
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

/** The criteria as the definition lists them (no application chosen). */
function DefinedCriteria({ def }: { def: ContractDef }) {
  const sides = bySide(def.criteria);
  return (
    <div className="space-y-3 text-sm">
      {(
        [
          [`Written by ${def.senderLabel}`, sides.written],
          [`Read by ${def.receiverLabel}`, sides.read],
        ] as const
      ).map(([title, items]) =>
        items.length ? (
          <div key={title}>
            <div className="mb-1 text-xs font-medium text-slate-500">{title}</div>
            <ul className="list-disc space-y-1 pl-5">
              {items.map((c) => (
                <li key={c.id}>{c.text}</li>
              ))}
            </ul>
          </div>
        ) : null,
      )}
    </div>
  );
}

// -- a contract of one application --------------------------------------------------------------------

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
  const vocabulary = useQuery(definitionsQuery).data?.vocabulary;
  const { subject, state, type } = view;
  const run = typeof state.fields.run === "number" ? state.fields.run : null;
  const style = STATUS_STYLE[state.status];
  const deadline = deadlineSpan(type.deadlineMinutes);
  return (
    <div className="space-y-4">
      {onBack && (
        <Button icon={ArrowLeft} variant="ghost" size="sm" onClick={onBack}>
          {subject.day && backLabel === "All applications" ? "All days" : backLabel}
        </Button>
      )}
      <div>
        <div className="text-xs font-medium tracking-wide text-slate-400 uppercase">
          Contract {type.code !== type.label ? `${type.code} · ` : ""}
          {type.label}
        </div>
        <h2 className="text-lg font-semibold">{subject.day ? dayLabel(subject.day) : subject.company || `Ticket #${subject.ticket}`}</h2>
        <div className="text-sm text-slate-500">{subject.day ? "One day of the job search" : subject.position}</div>
        <div className={`mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500 ${subject.day ? "hidden" : ""}`}>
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

      <div className="space-y-1 text-sm">
        <p className="text-xs text-slate-500">
          {type.senderLabel || type.sender} → {type.receiverLabel || type.receiver}
          {deadline && ` · deadline ${deadline}`}
        </p>
        {type.summary && <p>{type.summary}</p>}
        <Source doc={type.doc} problems={type.problems} used={state.definition} />
      </div>

      <div className={`space-y-1 rounded-lg border p-3 text-sm ${style.box}`}>
        <div className={`font-medium ${style.text}`}>
          {statusLabel(vocabulary, state.status)}
          {state.fault && ` · ${faultLabel(vocabulary, state.fault)}`}
        </div>
        <div className="text-xs text-slate-500">{vocabulary?.statuses?.[state.status]?.meaning}</div>
        {state.note && <div className="text-xs text-slate-500">{state.note}</div>}
        {state.deadline && <div className="text-xs text-slate-500">Deadline: {deadlineText(state.deadline)}</div>}
        {state.at ? (
          <div className="text-xs text-slate-400">
            Written {formatAgo(state.at)}
            {state.step != null && ` · step ${state.step}`}
            {state.run != null && ` of run ${state.run}`}
          </div>
        ) : (
          <div className="text-xs text-slate-400">Nothing was written yet{frozen ? " at this step" : ""}.</div>
        )}
      </div>

      {state.status === "red" && <IfRed view={view} vocabulary={vocabulary} frozen={frozen} />}
      {onRun && run !== null && (
        <Button icon={RefreshCw} size="sm" onClick={() => onRun(run)}>
          Open run {run} of the circle
        </Button>
      )}

      <section className="space-y-2">
        <SectionTitle hint="Every criterion of the contract with what was found. All passed: the contract is green.">Criteria</SectionTitle>
        <StateCriteria state={state} type={type} />
      </section>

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
                  <span className="font-medium">{statusLabel(vocabulary, h.status)}</span>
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

      <VaultText body={type.body} doc={type.doc} open={false} title="The contract as written in the vault" />
    </div>
  );
}

/** What exactly is wrong, what to do about it, and the repair that picks the work up. */
function IfRed({ view, vocabulary, frozen }: { view: ContractView; vocabulary: Vocabulary | undefined; frozen: boolean }) {
  const { state, type } = view;
  const failed = state.criteria.filter((c) => c.status === "failed");
  const general = failed.some((c) => c.fix) ? "" : type.fix;
  return (
    <section className="space-y-3 rounded-lg border border-red-300 p-3 dark:border-red-800">
      <SectionTitle hint={faultMeaning(vocabulary, state.fault)}>If it is red{state.fault && `: ${faultLabel(vocabulary, state.fault)}`}</SectionTitle>
      {state.reason && <p className="text-sm break-words">{state.reason}</p>}
      {failed.length > 0 && (
        <ul className="space-y-3 text-sm">
          {failed.map((c) => (
            <li key={c.id} className="space-y-1">
              <div className="flex items-start gap-2">
                <X className="mt-0.5 size-4 shrink-0 text-red-600" />
                <span className="font-medium">{c.text}</span>
              </div>
              <dl className="space-y-0.5 pl-6 text-xs">
                {c.detail && <Line term="Found">{c.detail}</Line>}
                {shownValue(c) && <Line term="Value">{shownValue(c)}</Line>}
                {c.fix && <Line term="What to do">{c.fix}</Line>}
              </dl>
            </li>
          ))}
        </ul>
      )}
      {general && (
        <p className="text-sm">
          <b className="font-medium">What to do:</b> {general}
        </p>
      )}
      {state.error && <pre className="max-h-40 overflow-auto rounded bg-slate-100 p-2 text-xs whitespace-pre-wrap dark:bg-black/30">{state.error}</pre>}
      {state.repair && !frozen && <RepairButton view={view} does={repairDoes(vocabulary, state.repair)} />}
    </section>
  );
}

const shownValue = (c: CriterionState): string => (c.value === null || c.value === undefined || c.value === "" ? "" : String(c.value));

function Line({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex gap-1.5">
      <dt className="shrink-0 text-slate-400">{term}:</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

const MARK = {
  passed: { icon: Check, tone: "text-emerald-600" },
  failed: { icon: X, tone: "text-red-600" },
  pending: { icon: Circle, tone: "text-slate-300 dark:text-slate-600" },
} as const;

/** The criteria of this version, grouped by who owes them, each with what was found. */
function StateCriteria({ state, type }: { state: ContractState; type: ContractDef }) {
  const sides = bySide(state.criteria ?? []);
  return (
    <div className="space-y-3 text-sm">
      {(
        [
          [`Written by ${type.senderLabel || type.sender}`, sides.written],
          [`Read by ${type.receiverLabel || type.receiver}`, sides.read],
        ] as const
      ).map(([title, items]) =>
        items.length ? (
          <div key={title}>
            <div className="mb-1 text-xs font-medium text-slate-500">{title}</div>
            <ul className="space-y-1.5">
              {items.map((c) => {
                const mark = MARK[c.status] ?? MARK.pending;
                return (
                  <li key={c.id} className="flex items-start gap-2">
                    <mark.icon className={`mt-0.5 size-4 shrink-0 ${mark.tone}`} aria-label={c.status} />
                    <span className="min-w-0 flex-1">
                      <span className={c.status === "pending" ? "text-slate-500" : ""}>{c.text}</span>
                      {(shownValue(c) || c.detail) && (
                        <span className={`block text-xs break-words ${c.status === "failed" ? "text-red-600 dark:text-red-400" : "text-slate-500"}`}>
                          {[shownValue(c), c.detail].filter(Boolean).join(" · ")}
                        </span>
                      )}
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>
        ) : null,
      )}
      {!state.criteriaStored && state.at && (
        <p className="text-xs text-slate-400">This version is from before criteria were stored with a contract: they were worked out just now.</p>
      )}
    </div>
  );
}

function RepairButton({ view, does }: { view: ContractView; does: string }) {
  const client = useQueryClient();
  const { state } = view;
  const inner = state.run !== null && state.contract !== view.type.code;
  const repair = useMutation({
    mutationFn: () =>
      requestRepair({ action: state.repair, ticket: state.ticket, run: state.run ?? undefined, agent: inner ? state.contract : undefined }),
    onSettled: () => client.invalidateQueries({ queryKey: ["room"] }),
  });
  const waiting = view.repairs.some((r) => r.state === "pending" && r.action === state.repair);
  return (
    <div className="space-y-1.5">
      <Button icon={Wrench} variant="primary" onClick={() => repair.mutate()} loading={repair.isPending} disabled={waiting}>
        {state.repairLabel || state.repair}
      </Button>
      <p className="text-xs text-slate-500">{waiting ? "Asked for; the worker takes it at its next round." : does}</p>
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
    const link = value.store === "code" ? null : knowledgePath(value.path);
    return (
      <span className="inline-flex items-start gap-1.5">
        <FileText className="mt-0.5 size-3.5 shrink-0 text-slate-400" />
        <span>
          {link ? (
            <KnowledgeLink path={link}>
              <span className="break-all">{value.path}</span>
            </KnowledgeLink>
          ) : (
            <span className="break-all">{value.path}</span>
          )}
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

// -- where an agent works in the vault ------------------------------------------------------------------

/** One line of the tree: an icon, the name (a link when the knowledge page can open it) and what to add. */
function TreeRow({
  kind,
  name,
  knowledge,
  italic = false,
  children,
}: {
  kind: "file" | "folder" | "pattern";
  name: string;
  knowledge: string | null;
  italic?: boolean;
  children?: ReactNode;
}) {
  const Icon = kind === "file" ? FileText : Folder;
  const text = <span className={`break-all ${italic ? "italic" : ""}`}>{name}</span>;
  return (
    <div className="flex items-start gap-1.5">
      <Icon className="mt-0.5 size-3.5 shrink-0 text-slate-400" />
      <span className="min-w-0">
        {knowledge ? <KnowledgeLink path={knowledge}>{text}</KnowledgeLink> : text}
        {children}
      </span>
    </div>
  );
}

/** A place of the vault with, for a folder, its first level below it. */
function AccessLine({ entry }: { entry: AccessEntry }) {
  const pattern = entry.kind === "pattern";
  const hint = accessHint(entry);
  const more = accessMore(entry.more);
  const children = entry.children ?? [];
  return (
    <li className="space-y-1">
      <TreeRow kind={entry.kind} name={entry.label} knowledge={pattern ? null : entry.knowledge} italic={pattern}>
        {hint && <span className="ml-1.5 text-xs text-slate-400">{hint}</span>}
        {entry.note && <span className="block text-xs text-slate-500">{entry.note}</span>}
      </TreeRow>
      {(children.length > 0 || more) && (
        <ul className="ml-1.5 space-y-1 border-l border-slate-200 pl-3 dark:border-slate-800">
          {children.map((child) => (
            <li key={`${child.kind}-${child.name}`}>
              <TreeRow kind={child.kind} name={child.name} knowledge={child.knowledge} />
            </li>
          ))}
          {more && <li className="text-xs text-slate-400">{more}</li>}
        </ul>
      )}
    </li>
  );
}

/** Where the agent of a block works: what it always gets, where it may look, and what it changes. */
function VaultAccess({ access }: { access: AccessEntry[] | undefined }) {
  const groups = accessGroups(access);
  if (!groups.length) return null;
  return (
    <section className="space-y-3">
      <SectionTitle>Vault access</SectionTitle>
      {groups.map((group) => (
        <div key={group.mode} className="space-y-1.5">
          <div>
            <div className="flex flex-wrap items-center gap-2 text-sm font-medium">
              {group.title}
              <Badge tone={group.tone}>{group.badge}</Badge>
            </div>
            <p className="text-xs text-slate-500">{group.hint}</p>
          </div>
          <ul className="space-y-2 text-sm">
            {group.entries.map((entry) => (
              <AccessLine key={`${entry.path}-${entry.label}`} entry={entry} />
            ))}
          </ul>
        </div>
      ))}
      <p className="text-xs text-slate-500">Technically the agent can read the whole vault. This is where it is meant to work.</p>
    </section>
  );
}

// -- a block -------------------------------------------------------------------------------------------

/**
 * A block as the vault defines it: what it is, the contracts it reads and writes, and for an
 * agent its settings and its prompt (they are part of the file).
 */
export function BlockPanel({
  block,
  waiting,
  states,
  onContract,
  onInside,
  onBack,
  backLabel = "Back",
}: {
  block: string;
  /** At an actionable: how many applications (or suggestions) wait here. */
  waiting?: number;
  /** The colour of each contract where one application or run is shown. */
  states?: Partial<Record<string, { status: Status }>>;
  onContract: (id: string) => void;
  /** Open the inside of this block (offered when it has one). */
  onInside?: () => void;
  onBack?: () => void;
  backLabel?: string;
}) {
  const query = useQuery(definitionsQuery);
  const defs = query.data;
  if (!defs) return <QueryState query={query} what="the definitions" />;
  const def = blockDef(defs, block);
  if (!def) {
    return (
      <div className="space-y-3">
        {onBack && (
          <Button icon={ArrowLeft} variant="ghost" size="sm" onClick={onBack}>
            {backLabel}
          </Button>
        )}
        <Notice tone="warn">The vault defines no block "{block}". It belongs to an earlier circle.</Notice>
      </div>
    );
  }
  const { reads, writes } = contractsAt(defs, block);
  const settings = Object.entries(def.settings).filter(([, v]) => v !== null && v !== undefined && v !== "");
  return (
    <div className="space-y-4">
      {onBack && (
        <Button icon={ArrowLeft} variant="ghost" size="sm" onClick={onBack}>
          {backLabel}
        </Button>
      )}
      <div className="space-y-2">
        <div>
          <div className="text-xs font-medium tracking-wide text-slate-400 uppercase" title={kindMeaning(defs.vocabulary, def.kind)}>
            {kindLabel(defs.vocabulary, def.kind)}
          </div>
          <h2 className="text-lg font-semibold">{def.label}</h2>
        </div>
        {def.summary && <p className="text-sm">{def.summary}</p>}
        <p className="text-xs text-slate-500">{kindMeaning(defs.vocabulary, def.kind)}</p>
        <Source doc={def.doc} problems={def.problems} />
      </div>
      {waiting !== undefined && (
        <Notice tone={waiting ? "accent" : "ok"}>
          {waiting
            ? `${waiting} ${def.process === "jobs" ? "suggestion" : "application"}${waiting === 1 ? " waits" : "s wait"} for you here.`
            : "Nothing waits for you here."}
        </Notice>
      )}
      {def.inside && onInside && (
        <Button icon={Layers} size="sm" onClick={onInside}>
          Open the inside
        </Button>
      )}
      {[
        ["Reads", reads],
        ["Writes", writes],
      ].map(([title, list]) =>
        (list as ContractDef[]).length ? (
          <section key={title as string} className="space-y-1.5">
            <SectionTitle>{title as string}</SectionTitle>
            <ul className="space-y-1.5">
              {(list as ContractDef[]).map((c) => (
                <li key={c.id} className="flex items-start gap-2 text-sm">
                  <ContractChip id={c.id} status={states?.[c.id]?.status ?? "grey"} compact onOpen={() => onContract(c.id)} />
                  <span className="min-w-0">
                    <span className="font-medium">{c.label}</span>
                    <span className="block text-xs text-slate-500">
                      {title === "Reads" ? `from ${c.senderLabel}` : `to ${c.receiverLabel}`}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          </section>
        ) : null,
      )}
      <VaultAccess access={def.access} />
      {settings.length > 0 && (
        <section>
          <SectionTitle hint="From the front matter of the file. Changing it there changes what runs.">Settings</SectionTitle>
          <dl className="divide-y divide-slate-100 text-sm dark:divide-slate-800">
            {settings.map(([key, value]) => (
              <div key={key} className="grid grid-cols-[8rem_1fr] gap-2 py-1.5">
                <dt className="text-slate-500">{key.replace(/_/g, " ")}</dt>
                <dd className="min-w-0 break-words">
                  <Value value={value} />
                </dd>
              </div>
            ))}
          </dl>
        </section>
      )}
      <VaultText
        body={def.body}
        doc={def.doc}
        title={def.prompts.length ? "The block as written in the vault, with its prompt" : "The block as written in the vault"}
      />
    </div>
  );
}

/** A day as the room shows it: "Wed 16 Dec 2026". */
export function dayLabel(day: string): string {
  const date = new Date(`${day}T12:00:00`);
  if (Number.isNaN(date.getTime())) return day;
  return date.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" });
}
