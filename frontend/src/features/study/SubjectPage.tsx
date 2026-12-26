import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowLeft, CalendarClock, ChevronDown, FileDown, ListTree, Pencil } from "lucide-react";
import { type ReactNode, useRef, useState } from "react";
import { DocEditor } from "../knowledge/DocEditor";
import { type Bank, type Grade, gradeCard, type Material, type StudyCard, subjectQuery, type SubjectDetail } from "./api";
import {
  banksByExam,
  type CardFilter,
  countdown,
  filterCards,
  formatExamDate,
  KIND_LABEL,
  STATUS_COLOR,
  STATUS_LABEL,
  topicStats,
} from "./format";
import { ReadinessBar } from "./StudyPage";
import { VoiceControls } from "./VoiceControls";
import { buttonClass, Loading } from "../../components/ui";

export type StudyTab = "script" | "material" | "questions" | "overview";

const TABS: [StudyTab, string][] = [
  ["script", "Script"],
  ["material", "Material"],
  ["questions", "Questions"],
  ["overview", "Overview"],
];

export function SubjectPage({
  subject,
  tab,
  onTab,
}: {
  subject: string;
  tab: StudyTab;
  onTab: (tab: StudyTab) => void;
}) {
  const detail = useQuery(subjectQuery(subject));
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["study"] });

  if (detail.isError)
    return (
      <div className="p-8">
        <BackLink />
        <p className="mt-4 text-slate-500">This subject does not exist (anymore).</p>
      </div>
    );
  if (!detail.data) return <Loading className="p-8" />;
  const d = detail.data;

  return (
    <div className="mx-auto max-w-4xl space-y-5 p-4 sm:p-8">
      <BackLink />
      <Head d={d} />
      <VoiceControls />
      <nav className="flex gap-1 border-b border-slate-200 dark:border-slate-800">
        {TABS.map(([key, label]) => (
          <button
            key={key}
            onClick={() => onTab(key)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium ${
              tab === key
                ? "border-accent-600 text-accent-700 dark:text-accent-300"
                : "border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
            }`}
          >
            {label}
            {key === "questions" && <span className="ml-1.5 text-xs text-slate-400">{d.cards}</span>}
          </button>
        ))}
        <Link
          to="/print/study/$subject"
          params={{ subject: d.key }}
          search={{ part: tab }}
          target="_blank"
          className="mb-1 ml-auto inline-flex items-center gap-1.5 self-center rounded-lg px-2.5 py-1 text-sm text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:hover:bg-slate-800 dark:hover:text-slate-200"
          title={`Only this tab as a PDF (print dialog → Save as PDF)`}
        >
          <FileDown className="size-4" /> <span className="hidden sm:inline">{TABS.find(([k]) => k === tab)?.[1]}</span> PDF
        </Link>
      </nav>
      {tab === "script" && <ScriptTab d={d} onSaved={refresh} />}
      {tab === "material" && <MaterialTab d={d} onSaved={refresh} />}
      {tab === "questions" && <QuestionsTab d={d} onSaved={refresh} />}
      {tab === "overview" && (
        <DocEditor key={d.subjectFile} path={d.subjectFile} title="Subject overview (_Fach.md)" onSaved={refresh} />
      )}
    </div>
  );
}

function BackLink() {
  return (
    <Link to="/study" className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800 dark:hover:text-slate-200">
      <ArrowLeft className="size-4" /> Study
    </Link>
  );
}

function Head({ d }: { d: SubjectDetail }) {
  return (
    <header className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="min-w-0 flex-1 text-2xl font-semibold">{d.name}</h1>
        <Link
          to="/print/study/$subject"
          params={{ subject: d.key }}
          search={{}}
          target="_blank"
          className={`${buttonClass("ghost")}`}
          title="Script, material, questions and overview as one PDF (print dialog → Save as PDF)"
        >
          <FileDown className="size-4" /> Export all as PDF
        </Link>
      </div>
      <div className="grid gap-2 sm:grid-cols-2">
        {d.exams.map((e) => {
          const stats = topicStats(d.progress, e.topics);
          return (
            <div
              key={e.date}
              className={`space-y-2 rounded-xl border p-3 text-sm ${e.past ? "border-slate-200 opacity-70 dark:border-slate-800" : "border-accent-200 dark:border-accent-900"}`}
            >
              <div className="flex flex-wrap items-center gap-2">
                <CalendarClock className="size-4 text-slate-500" />
                <span className="font-medium">
                  {KIND_LABEL[e.kind]} {formatExamDate(e.date)}
                </span>
                <span className="text-xs text-slate-500">{countdown(e.date)}</span>
              </div>
              {e.format && <div className="text-slate-600 dark:text-slate-300">{e.format}</div>}
              {d.exams.length > 1 && <div className="text-xs text-slate-500">{e.topics.join(" · ")}</div>}
              <ReadinessBar secure={stats.secure} cards={stats.cards} />
              {!e.past && (
                <div className="flex flex-wrap gap-x-4 text-xs text-slate-500">
                  <span>{stats.dueNow} due now</span>
                  {stats.minutesPerDay !== null && <span>≈ {stats.minutesPerDay} min/day</span>}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </header>
  );
}

// -- script ---------------------------------------------------------------------

/**
 * The script: every "… - Lesen.md" chapter of the subject, one below the other, to read
 * in one go. The contents list the chapters with their sections.
 */
function ScriptTab({ d, onSaved }: { d: SubjectDetail; onSaved: () => void }) {
  const viewRef = useRef<HTMLDivElement>(null);
  if (d.script.length === 0)
    return (
      <p className="text-sm text-slate-500">
        No script yet. A note named “Topic - Lesen.md” in the subject folder becomes a chapter; “reihenfolge:” in its
        frontmatter sets the order.
      </p>
    );
  const jump = (chapter: number, section?: string) => {
    const part = viewRef.current?.querySelector(`[data-chapter="${chapter}"]`);
    const target = section
      ? [...(part?.querySelectorAll("h2") ?? [])].find((h) => h.textContent?.trim() === section)
      : part;
    target?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  const contents = (onJump: typeof jump) => (
    <ol className="space-y-2 text-sm">
      {d.script.map((chapter, i) => (
        <li key={chapter.file}>
          <button
            onClick={() => onJump(i)}
            className="rounded px-1.5 py-0.5 text-left font-medium hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            {i + 1}. {chapter.title}
          </button>
          <TocList sections={chapter.sections} onJump={(s) => onJump(i, s)} />
        </li>
      ))}
    </ol>
  );
  return (
    <div className="min-[88rem]:-ml-[15rem] min-[88rem]:grid min-[88rem]:grid-cols-[13rem_1fr] min-[88rem]:gap-8">
      <aside className="sticky top-4 hidden max-h-[calc(100vh-2rem)] self-start overflow-y-auto min-[88rem]:block">
        <h3 className="mb-1 text-xs font-semibold tracking-wide text-slate-500 uppercase">Contents</h3>
        {contents(jump)}
      </aside>
      <div className="min-w-0 space-y-3">
        <ScriptContentsBar count={d.script.length}>
          {(close) =>
            contents((chapter, section) => {
              close();
              jump(chapter, section);
            })
          }
        </ScriptContentsBar>
        <div ref={viewRef} className="space-y-6">
          {d.script.map((chapter, i) => (
            <div key={chapter.file} data-chapter={i} className="scroll-mt-4">
              <DocEditor path={chapter.file} title={`${i + 1}. ${chapter.title}`} onSaved={onSaved} />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function ScriptContentsBar({ count, children }: { count: number; children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-xl border border-slate-200 min-[88rem]:hidden dark:border-slate-800">
      <button
        onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm font-medium text-slate-600 dark:text-slate-300"
      >
        <ListTree className="size-4" /> Contents{" "}
        <span className="text-xs font-normal text-slate-400">
          {count} {count === 1 ? "chapter" : "chapters"}
        </span>
        <ChevronDown className={`ml-auto size-4 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div className="border-t border-slate-200 px-1.5 py-2 dark:border-slate-800">
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  );
}

// -- material -------------------------------------------------------------------

function MaterialTab({ d, onSaved }: { d: SubjectDetail; onSaved: () => void }) {
  const [selected, setSelected] = useState(0);
  if (d.material.length === 0)
    return <p className="text-sm text-slate-500">No learning text yet. Every note in the subject folder that is not a question bank counts as one.</p>;
  const material = d.material[Math.min(selected, d.material.length - 1)];
  return (
    <div className="space-y-3">
      {d.material.length > 1 && (
        <div className="flex flex-wrap gap-1.5">
          {d.material.map((m, i) => (
            <button
              key={m.file}
              onClick={() => setSelected(i)}
              className={`rounded-full px-3 py-1 text-sm ${m === material ? "bg-accent-600 text-white" : "bg-slate-100 dark:bg-slate-800"}`}
            >
              {m.title}
            </button>
          ))}
        </div>
      )}
      <MaterialFile key={material.file} material={material} onSaved={onSaved} />
    </div>
  );
}

function MaterialFile({ material, onSaved }: { material: Material; onSaved: () => void }) {
  const viewRef = useRef<HTMLDivElement>(null);
  const jump = (section: string) => {
    const headings = viewRef.current?.querySelectorAll("h2") ?? [];
    const target = [...headings].find((h) => h.textContent?.trim() === section);
    target?.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  const hasToc = material.sections.length > 0;
  // Wide screens: the contents column hangs in the free margin left of the page column
  // (negative margin), so the text keeps the full width it has without a TOC. Below that,
  // a collapsible "Contents" bar above the text.
  return (
    <div className={hasToc ? "min-[88rem]:-ml-[15rem] min-[88rem]:grid min-[88rem]:grid-cols-[13rem_1fr] min-[88rem]:gap-8" : ""}>
      {hasToc && (
        <aside className="sticky top-4 hidden max-h-[calc(100vh-2rem)] self-start overflow-y-auto min-[88rem]:block">
          <h3 className="mb-1 text-xs font-semibold tracking-wide text-slate-500 uppercase">Contents</h3>
          <TocList sections={material.sections} onJump={jump} />
        </aside>
      )}
      <div className="min-w-0 space-y-3">
        {hasToc && <TocBar sections={material.sections} onJump={jump} />}
        <DocEditor path={material.file} title={material.title} onSaved={onSaved} viewRef={viewRef} />
      </div>
    </div>
  );
}

function TocList({ sections, onJump }: { sections: string[]; onJump: (section: string) => void }) {
  return (
    <ul className="space-y-0.5 text-sm">
      {sections.map((s) => (
        <li key={s}>
          <button
            onClick={() => onJump(s)}
            className="rounded px-1.5 py-0.5 text-left text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            {s}
          </button>
        </li>
      ))}
    </ul>
  );
}

function TocBar({ sections, onJump }: { sections: string[]; onJump: (section: string) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-xl border border-slate-200 min-[88rem]:hidden dark:border-slate-800">
      <button
        onClick={() => setOpen(!open)}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm font-medium text-slate-600 dark:text-slate-300"
      >
        <ListTree className="size-4" /> Contents <span className="text-xs font-normal text-slate-400">{sections.length}</span>
        <ChevronDown className={`ml-auto size-4 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div className="border-t border-slate-200 px-1.5 py-2 dark:border-slate-800">
          <TocList
            sections={sections}
            onJump={(s) => {
              setOpen(false);
              onJump(s);
            }}
          />
        </div>
      )}
    </div>
  );
}

// -- questions ------------------------------------------------------------------

const FILTERS: [CardFilter, string][] = [
  ["all", "All"],
  ["shaky", "Shaky"],
  ["new", "New"],
];

function QuestionsTab({ d, onSaved }: { d: SubjectDetail; onSaved: () => void }) {
  const [filter, setFilter] = useState<CardFilter>("all");
  const [editing, setEditing] = useState<string | null>(null);
  const all = d.banks.flatMap((b) => b.cards);

  if (editing !== null)
    return (
      <div className="space-y-3">
        <button onClick={() => setEditing(null)} className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-800 dark:hover:text-slate-200">
          <ArrowLeft className="size-4" /> Back to the cards
        </button>
        <DocEditor key={editing} path={editing} startInEdit onSaved={onSaved} />
      </div>
    );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-1.5">
        {FILTERS.map(([key, label]) => (
          <button
            key={key}
            onClick={() => setFilter(key)}
            className={`rounded-full px-3 py-1 text-sm ${filter === key ? "bg-accent-600 text-white" : "bg-slate-100 dark:bg-slate-800"}`}
          >
            {label} <span className="opacity-70">{filterCards(all, key).length}</span>
          </button>
        ))}
        <span className="ml-auto flex flex-wrap gap-3 text-xs text-slate-500">
          {(Object.keys(STATUS_LABEL) as (keyof typeof STATUS_LABEL)[]).map((s) => (
            <span key={s} className="inline-flex items-center gap-1">
              <span className={`size-2 rounded-full ${STATUS_COLOR[s]}`} /> {STATUS_LABEL[s]}
            </span>
          ))}
        </span>
      </div>
      {d.banks.length === 0 && <p className="text-sm text-slate-500">No question bank yet (files named “… - Prüfen.md”).</p>}
      {banksByExam(d.banks).map((group) => (
        <section key={group.exam ?? "none"} className="space-y-4">
          {(d.exams.length > 1 || group.exam === null) && (
            <h2 className="flex items-center gap-2 text-sm font-semibold tracking-wide text-slate-500 uppercase">
              <CalendarClock className="size-4" />
              {group.exam ? `${formatExamDate(group.exam)} · ${countdown(group.exam)}` : "No date"}
            </h2>
          )}
          {group.banks.map((bank) => (
            <BankCards key={bank.file} subject={d.key} bank={bank} filter={filter} onEdit={() => setEditing(bank.file)} />
          ))}
        </section>
      ))}
    </div>
  );
}

function BankCards({
  subject,
  bank,
  filter,
  onEdit,
}: {
  subject: string;
  bank: Bank;
  filter: CardFilter;
  onEdit: () => void;
}) {
  const cards = filterCards(bank.cards, filter);
  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 dark:border-slate-800">
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 bg-slate-50 px-3 py-2 dark:border-slate-800 dark:bg-slate-900">
        <div className="min-w-0 flex-1">
          <span className="font-medium">{bank.topic}</span>
          <span className="ml-2 text-xs text-slate-500">
            {cards.length === bank.cards.length ? `${bank.cards.length} cards` : `${cards.length} of ${bank.cards.length} cards`}
            {bank.ownExam && " · own exam date"}
          </span>
        </div>
        <Link
          to="/knowledge/$"
          params={{ _splat: bank.file }}
          className={`${buttonClass("ghost")}`}
        >
          <span className="hidden sm:inline">Open in</span> Knowledge
        </Link>
        <button onClick={onEdit} className={`${buttonClass("ghost")}`}>
          <Pencil className="size-4" /> Edit
        </button>
      </div>
      {cards.length === 0 ? (
        <p className="p-4 text-sm text-slate-500">No cards match this filter.</p>
      ) : (
        <ul className="divide-y divide-slate-100 dark:divide-slate-800/70">
          {cards.map((c) => (
            <CardRow key={c.id} subject={subject} card={c} />
          ))}
        </ul>
      )}
    </div>
  );
}

function practised(card: StudyCard): string {
  if (!card.lastAt) return "never practised";
  const when = new Date(card.lastAt).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  const tally = [
    card.wrong && `${card.wrong}× wrong`,
    card.partial && `${card.partial}× partial`,
    card.known && "marked known",
  ].filter(Boolean);
  return `${card.seen}× practised, last ${when}${tally.length ? ` (${tally.join(", ")})` : ""}`;
}

const gradeBtn =
  "rounded px-1.5 py-0.5 text-xs text-slate-500 hover:bg-slate-100 hover:text-slate-800 disabled:opacity-50 dark:hover:bg-slate-800 dark:hover:text-slate-200";

function CardRow({ subject, card }: { subject: string; card: StudyCard }) {
  const fields = Object.entries(card.fields);
  const queryClient = useQueryClient();
  const grade = useMutation({
    mutationFn: (result: Grade) => gradeCard(subject, card.id, result),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["study"] }),
  });
  const canCorrect = card.lastResult === "partial" || card.lastResult === "wrong";
  const isKnown = card.lastResult === "known";
  return (
    <li className="space-y-1.5 px-3 py-3">
      <div className="flex items-start gap-2">
        <span
          className={`mt-1.5 size-2.5 shrink-0 rounded-full ${STATUS_COLOR[card.status]}`}
          title={`${STATUS_LABEL[card.status]} – ${practised(card)}`}
        />
        <div className="min-w-0 flex-1">
          <div className="font-medium">{card.title}</div>
          <div className="text-xs text-slate-400">
            <span className="font-mono">{card.id}</span> · {STATUS_LABEL[card.status]} · {practised(card)}
          </div>
          {grade.isError && <div className="text-xs text-red-600">{grade.error.message}</div>}
        </div>
        <div className="flex shrink-0 flex-wrap justify-end gap-1">
          {canCorrect && (
            <button
              className={gradeBtn}
              disabled={grade.isPending}
              onClick={() => grade.mutate("correct")}
              title="The last answer was right after all: count it as correct"
            >
              Count as correct
            </button>
          )}
          {!isKnown && (
            <button
              className={gradeBtn}
              disabled={grade.isPending}
              onClick={() => grade.mutate("known")}
              title="Trivial or already known: move to the top box (asked again shortly before the exam)"
            >
              Mark known
            </button>
          )}
        </div>
      </div>
      {fields.length > 0 && (
        <dl className="ml-4.5 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
          {fields.map(([key, value]) => (
            <div key={key} className="contents">
              <dt className="text-slate-500">{key}</dt>
              <dd className="min-w-0 text-slate-800 dark:text-slate-200">{value}</dd>
            </div>
          ))}
        </dl>
      )}
    </li>
  );
}
