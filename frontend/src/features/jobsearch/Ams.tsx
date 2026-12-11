/**
 * Referral letters of the employment service (AMS): postings the owner has to apply to,
 * whether they suit him or not. Kept apart from the recommendations: no yes or no, and
 * nothing here teaches the AI what he likes.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ChevronDown, ChevronRight, ExternalLink, FileText, Loader2, RotateCw, Send, Trash2, Upload } from "lucide-react";
import { useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Badge, Button, buttonClass, Card, EmptyState, Notice, QueryState } from "../../components/ui";
import {
  applyToReferral,
  deleteReferral,
  type Referral,
  type Referrals,
  referralsQuery,
  retryReferral,
  setReported,
  uploadReferral,
} from "./amsApi";
import { deadline, formatSalary } from "./format";
import { FitBadges } from "./posting";
import { Points } from "./Recommendations";

const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));

function useRefresh() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: ["ams"] });
}

function UploadButton() {
  const input = useRef<HTMLInputElement>(null);
  const refresh = useRefresh();
  const upload = useMutation({ mutationFn: uploadReferral, onSettled: refresh });
  return (
    <div className="flex flex-wrap items-center gap-3">
      <input
        ref={input}
        type="file"
        accept="application/pdf"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) upload.mutate(file);
          e.target.value = "";
        }}
      />
      <Button variant="primary" icon={Upload} loading={upload.isPending} onClick={() => input.current?.click()}>
        Upload a referral letter
      </Button>
      {upload.isError && <span className="text-sm text-red-600">Upload failed: {errorText(upload.error)}</span>}
    </div>
  );
}

/** The days left to report back, or that it is done. */
function ReportBadge({ item }: { item: Referral }) {
  if (item.reported) return <Badge tone="ok">reported to AMS</Badge>;
  const due = deadline(item.reportBy);
  if (!due) return null;
  return (
    <Badge tone={due.tone} title={`Report back to the office by ${item.reportBy}`}>
      report back: {due.text}
    </Badge>
  );
}

function Application({ item, data }: { item: Referral; data: Referrals }) {
  const refresh = useRefresh();
  const apply = useMutation({ mutationFn: () => applyToReferral(item.id), onSettled: refresh });
  const report = useMutation({ mutationFn: (done: boolean) => setReported(item.id, done), onSettled: refresh });
  const started = item.application;
  if (!started) {
    return (
      <div className="flex flex-wrap items-center gap-3">
        <Button
          size="sm"
          variant="primary"
          icon={Send}
          loading={apply.isPending}
          disabled={!data.configured}
          title={data.configured ? undefined : `Not set up: ${data.missing.join(", ")}`}
          onClick={() => apply.mutate()}
        >
          Apply now
        </Button>
        {apply.error && <span className="text-xs text-red-600">{errorText(apply.error)}</span>}
        {apply.data && !apply.data.active && (
          <span className="text-xs text-amber-700">The ticket could not be moved: move it to Active on the board.</span>
        )}
      </div>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      <Badge tone={started.status === "sent" ? "ok" : "accent"}>{started.status === "sent" ? "application sent" : "in application"}</Badge>
      <a href={started.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-sm hover:underline">
        Ticket #{started.issue} <ExternalLink className="size-3.5 text-slate-400" />
      </a>
      <Link to="/reviews/$" params={{ _splat: started.folder }} className="text-sm text-accent-700 hover:underline dark:text-accent-300">
        Review the documents
      </Link>
      <label className="inline-flex items-center gap-2 text-sm">
        <input type="checkbox" checked={Boolean(item.reported)} disabled={report.isPending} onChange={(e) => report.mutate(e.target.checked)} />
        Reported to AMS
      </label>
    </div>
  );
}

function Waiting({ item, data }: { item: Referral; data: Referrals }) {
  const refresh = useRefresh();
  const retry = useMutation({ mutationFn: () => retryReferral(item.id), onSettled: refresh });
  const remove = useMutation({ mutationFn: () => deleteReferral(item.id), onSettled: refresh });
  if (item.state === "failed") {
    return (
      <Notice tone="error">
        <div className="space-y-2">
          <div>{item.posting ? "The assessment failed" : "This letter could not be read"}: {item.error || "unknown error"}</div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" icon={RotateCw} loading={retry.isPending} onClick={() => retry.mutate()}>
              Try again
            </Button>
            {!item.application && (
              <Button
                size="sm"
                variant="ghost"
                icon={Trash2}
                loading={remove.isPending}
                onClick={() => {
                  if (window.confirm("Remove this referral and its PDF?")) remove.mutate();
                }}
              >
                Remove
              </Button>
            )}
          </div>
        </div>
      </Notice>
    );
  }
  const what = item.state === "reading" ? "The letter is being read" : "The AI assesses the posting";
  return (
    <div role="status" className="flex items-center gap-2 text-xs text-slate-500">
      {data.reader && <Loader2 className="size-3.5 animate-spin" />}
      {data.reader ? `${what}; this takes a few minutes.` : "Waiting for the worker: no reader is set up (agents/ams-reader.md)."}
    </div>
  );
}

function ReferralCard({ item, data }: { item: Referral; data: Referrals }) {
  const [open, setOpen] = useState(false);
  const p = item.posting;
  const a = item.assessment;
  const facts = p ? [p.company, p.place, formatSalary(p.salary)].filter(Boolean) : [];
  const letter = [item.office, item.received && `letter of ${item.received}`, item.order && `order ${item.order}`].filter(Boolean);
  return (
    <Card className="space-y-3 text-sm">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-baseline gap-2">
            {p?.url ? (
              <a href={p.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-baseline gap-1 font-medium hover:underline">
                {p.title} <ExternalLink className="size-3.5 self-center text-slate-400" />
              </a>
            ) : (
              <span className="font-medium">{p?.title ?? "Referral letter"}</span>
            )}
            <ReportBadge item={item} />
            {item.fit && <FitBadges fit={item.fit} />}
            {a?.fit != null && <Badge title="How well the posting fits you, as the AI sees it">AI fit {a.fit}</Badge>}
          </div>
          {facts.length > 0 && <div className="text-slate-600 dark:text-slate-300">{facts.join(" · ")}</div>}
          {letter.length > 0 && <div className="text-xs text-slate-500">{letter.join(" · ")}</div>}
        </div>
        {item.pdfUrl && (
          <a href={item.pdfUrl} target="_blank" rel="noreferrer" className={buttonClass("ghost", "sm")}>
            <FileText className="size-3.5" /> Open PDF
          </a>
        )}
      </div>
      {item.state !== "ready" && <Waiting item={item} data={data} />}
      {a?.summary && <p>{a.summary}</p>}
      {a && (
        <div className="grid gap-3 sm:grid-cols-3">
          <Points title="Speaks for you" items={a.strengths} tone="text-emerald-700 dark:text-emerald-400" />
          <Points title="Gaps" items={a.gaps} tone="text-amber-700 dark:text-amber-400" />
          <Points title="Red flags" items={a.redFlags} tone="text-red-700 dark:text-red-400" />
        </div>
      )}
      {a?.homeOffice && <p className="text-xs text-slate-500">Home office: {a.homeOffice}</p>}
      {item.apply.how && <p className="text-xs text-slate-500">How to apply: {item.apply.how}</p>}
      {p && (
        <div className="flex flex-wrap items-center gap-3">
          <Application item={item} data={data} />
          <Button size="sm" variant="ghost" icon={open ? ChevronDown : ChevronRight} onClick={() => setOpen(!open)}>
            {open ? "Hide the posting" : "Read the posting"}
          </Button>
        </div>
      )}
      {open && (
        <div className="space-y-3">
          {a && a.questions.length > 0 && <Points title="To clarify in an interview" items={a.questions} tone="text-slate-600 dark:text-slate-300" />}
          <div className="prose prose-sm prose-slate max-w-none dark:prose-invert">
            <Markdown remarkPlugins={[remarkGfm]}>{item.description}</Markdown>
          </div>
        </div>
      )}
    </Card>
  );
}

export function AmsView() {
  const referrals = useQuery(referralsQuery);
  const data = referrals.data;
  if (!data) return <QueryState query={referrals} rows={2} what="the referrals" />;
  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600 dark:text-slate-300">
        Postings the employment service assigned to you. You have to apply, so there is no yes or no here, and the AI learns
        nothing from them: neither what you like nor how you write.
      </p>
      <UploadButton />
      {data.items.length === 0 ? (
        <EmptyState icon={FileText} title="No referral letters yet">
          Upload the PDF you got from the employment service. LifeOS keeps it, reads the posting, and assesses it like a
          recommended job.
        </EmptyState>
      ) : (
        data.items.map((item) => <ReferralCard key={item.id} item={item} data={data} />)
      )}
    </div>
  );
}
