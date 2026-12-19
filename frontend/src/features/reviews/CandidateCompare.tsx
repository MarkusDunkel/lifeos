// Two candidates of one application side by side, blind: first a mark for each writer's
// draft, then the choice between the final versions. Who wrote which is shown afterwards.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, Lock } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Input, Notice, Segmented, Select } from "../../components/ui";
import { PdfView } from "../review/PdfView";
import { errorText } from "../review/ReviewPane";
import {
  type Candidate,
  type CandidateDocument,
  type CandidateState,
  candidatesQuery,
  candidateViewUrl,
  chooseCandidate,
  type Margin,
  OUTCOME_LABELS,
  type Outcome,
  outcomeText,
  rateDraft,
  setOutcome,
  type Stage,
  startStage,
} from "./candidates";

const QUESTION = "Is this me: my path, my reasons, and could I defend every sentence in an interview?";
const MARKS = [1, 2, 3, 4, 5];
const noRegion = () => undefined;

export function CandidateCompare({ state, onChosen }: { state: CandidateState; onChosen: () => void }) {
  const queryClient = useQueryClient();
  const [stage, setStage] = useState<Stage>(() => startStage(state));
  const [document, setDocument] = useState<CandidateDocument>("letter");
  const [reason, setReason] = useState(state.reason);
  const folder = state.folder;
  const update = (next: CandidateState) => queryClient.setQueryData(candidatesQuery(folder).queryKey, next);
  const choose = useMutation({
    mutationFn: (v: { key: string; margin: Margin }) => chooseCandidate(folder, v.key, v.margin, reason),
    onSuccess: (next) => {
      update(next);
      // the chosen candidate is the application's documents now
      void queryClient.invalidateQueries({ queryKey: ["reviews", "package"] });
      void queryClient.invalidateQueries({ queryKey: ["sheets"] });
      onChosen();
    },
  });
  const shown = state.candidates.filter((c) => c.final);
  const locked = !state.rated;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 px-4 py-2 dark:border-slate-800">
        <Segmented
          label="Stage"
          value={stage}
          onChange={setStage}
          options={[
            { id: "draft", label: "Writer's drafts" },
            {
              id: "final",
              label: (
                <span className="inline-flex items-center gap-1">
                  {locked && <Lock className="size-3" />} Final versions
                </span>
              ),
              disabled: locked,
              title: locked ? "Mark both writer's drafts first" : undefined,
            },
          ]}
        />
        <Segmented
          label="Document"
          value={document}
          onChange={setDocument}
          options={[
            { id: "letter", label: "Cover letter" },
            { id: "cv", label: "CV" },
          ]}
        />
        <p className="min-w-0 flex-1 text-xs text-slate-500">
          {stage === "draft"
            ? "What each writer made, before its editor read it. A mark for each, not a comparison: a rough draft can be the right material."
            : state.chosen
              ? "Your choice stands until the application is sent; you can still change it."
              : "What each editor made of its draft. Choose the one you would send."}
        </p>
        {!state.counts && <Badge tone="warn">does not count for the pairs</Badge>}
      </div>
      {stage === "final" && !state.sent && (
        <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 px-4 py-2 dark:border-slate-800">
          <label className="flex min-w-0 flex-1 items-center gap-2 text-xs text-slate-500">
            Why (optional)
            <Input
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="What made the difference?"
              className="min-w-0 flex-1"
            />
          </label>
        </div>
      )}
      {choose.isError && (
        <Notice tone="error" className="m-2">
          Could not choose: {errorText(choose.error)}
        </Notice>
      )}
      <div className="grid min-h-0 flex-1 grid-cols-1 divide-slate-200 overflow-y-auto md:grid-cols-2 md:divide-x md:overflow-hidden dark:divide-slate-800">
        {shown.map((c) => (
          <section key={c.key} className="flex min-h-[70vh] min-w-0 flex-col md:min-h-0">
            <Head candidate={c} chosen={state.chosen === c.key} margin={state.margin} />
            <div className="min-h-0 flex-1">
              {c[stage] ? (
                <PdfView
                  url={candidateViewUrl(folder, c.key, stage, document)}
                  title={`Candidate ${c.key} – ${stage} ${document}`}
                  items={[]}
                  reviewing={false}
                  focus={null}
                  onRegion={noRegion}
                  onPick={noRegion}
                />
              ) : (
                <p className="p-6 text-sm text-slate-500">This candidate has no {stage}.</p>
              )}
            </div>
            {stage === "draft" ? (
              <Mark folder={folder} candidate={c} fixed={state.sent} onSaved={update} />
            ) : (
              !state.sent && (
                <div className="flex flex-wrap items-center gap-2 border-t border-slate-200 px-3 py-2 dark:border-slate-800">
                  <Button
                    variant="primary"
                    size="sm"
                    icon={Check}
                    loading={choose.isPending && choose.variables?.key === c.key && choose.variables.margin === "clear"}
                    disabled={choose.isPending}
                    onClick={() => choose.mutate({ key: c.key, margin: "clear" })}
                  >
                    Choose: clearly better
                  </Button>
                  <Button
                    size="sm"
                    loading={choose.isPending && choose.variables?.key === c.key && choose.variables.margin === "close"}
                    disabled={choose.isPending}
                    onClick={() => choose.mutate({ key: c.key, margin: "close" })}
                  >
                    Choose: slightly better
                  </Button>
                </div>
              )
            )}
          </section>
        ))}
      </div>
    </div>
  );
}

function Head({ candidate: c, chosen, margin }: { candidate: Candidate; chosen: boolean; margin: Margin | null }) {
  const revealed = c.pair != null;
  return (
    <header className="flex flex-wrap items-center gap-2 border-b border-slate-200 px-3 py-1.5 text-sm dark:border-slate-800">
      <span className="font-medium">Candidate {c.key}</span>
      {chosen && <Badge tone="ok">chosen{margin ? ` · ${margin === "clear" ? "clearly" : "slightly"} better` : ""}</Badge>}
      {revealed && (
        <Badge tone="accent">
          {c.label ?? `Pair ${c.pair}`} · v{c.version}
        </Badge>
      )}
      {revealed && c.kept != null && (
        <span className="text-xs text-slate-500" title="The share of the writer's letter that is still in the final version">
          {Math.round(c.kept * 100)}% of the draft kept
        </span>
      )}
      {revealed && c.invite != null && (
        <span className="text-xs text-slate-500" title={c.summary ?? undefined}>
          editor would have invited the draft {c.invite}/5
        </span>
      )}
      <span className="ml-auto text-xs text-slate-500">
        {c.sheet === "none" ? "without project sheet" : c.sheet ? `with project sheet ${c.sheet}` : ""}
      </span>
    </header>
  );
}

/** The owner's mark for one writer's draft. */
function Mark({
  folder,
  candidate: c,
  fixed,
  onSaved,
}: {
  folder: string;
  candidate: Candidate;
  fixed: boolean;
  onSaved: (next: CandidateState) => void;
}) {
  const [note, setNote] = useState(c.rating?.note ?? "");
  const save = useMutation({
    mutationFn: (score: number) => rateDraft(folder, c.key, score, note),
    onSuccess: onSaved,
  });
  const score = c.rating?.score;
  const saveNote = () => {
    if (score && note !== (c.rating?.note ?? "")) save.mutate(score);
  };
  return (
    <div className="space-y-1.5 border-t border-slate-200 px-3 py-2 dark:border-slate-800">
      <p className="text-xs text-slate-500">{QUESTION}</p>
      <div className="flex flex-wrap items-center gap-2">
        <div role="group" aria-label={`Mark for the draft of candidate ${c.key}`} className="inline-flex gap-1">
          {MARKS.map((n) => (
            <Button
              key={n}
              size="sm"
              variant={score === n ? "primary" : "secondary"}
              aria-pressed={score === n}
              disabled={fixed || save.isPending}
              title={n === 1 ? "not me" : n === 5 ? "exactly me" : undefined}
              onClick={() => save.mutate(n)}
            >
              {n}
            </Button>
          ))}
        </div>
        <Input
          value={note}
          disabled={fixed}
          onChange={(e) => setNote(e.target.value)}
          onBlur={saveNote}
          placeholder="What is missing or off? (optional)"
          className="min-w-0 flex-1"
        />
      </div>
      {save.isError && <p className="text-xs text-red-600">Could not save: {errorText(save.error)}</p>}
    </div>
  );
}

/** How a sent application ended; the board sets it too when the ticket moves on. */
export function OutcomeChoice({ state }: { state: CandidateState }) {
  const queryClient = useQueryClient();
  const save = useMutation({
    mutationFn: (outcome: Outcome | null) => setOutcome(state.folder, outcome),
    onSuccess: (next) => queryClient.setQueryData(candidatesQuery(state.folder).queryKey, next),
  });
  const said = state.outcome.assumed ? "" : (state.outcome.outcome ?? "");
  return (
    <label className="flex items-center gap-1.5 text-xs text-slate-500" title={`Outcome: ${outcomeText(state.outcome)}`}>
      Outcome
      <Select
        value={said}
        disabled={save.isPending}
        onChange={(e) => save.mutate(e.target.value ? (e.target.value as Outcome) : null)}
      >
        <option value="">{state.outcome.assumed ? "no answer (six weeks)" : "open"}</option>
        {(Object.keys(OUTCOME_LABELS) as Outcome[]).map((o) => (
          <option key={o} value={o}>
            {OUTCOME_LABELS[o]}
          </option>
        ))}
      </Select>
    </label>
  );
}
