import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowLeft, Check, ExternalLink, FileText, RefreshCw, Send, TriangleAlert, X } from "lucide-react";
import { useMemo, useState } from "react";
import { treeQuery } from "../knowledge/api";
import { flattenFiles } from "../knowledge/links";
import { MarkdownView } from "../knowledge/MarkdownView";
import { formatTime } from "../workspaces/review";
import { PdfView } from "../review/PdfView";
import { errorText, plural, type PreviewContext, ReviewPane } from "../review/ReviewPane";
import {
  packageQuery,
  packagesQuery,
  pendingComments,
  type ReviewDocument,
  roundsApi,
  type SendResult,
  sendFeedback,
  ticketUrl,
  viewUrl,
} from "./api";
import { buttonClass, Loading, Segmented, Select } from "../../components/ui";
import { CandidateCompare, OutcomeChoice } from "./CandidateCompare";
import { candidatesQuery, isApplicationFolder, startMode } from "./candidates";
import {
  applicationAddressQuery,
  applicationSheetQuery,
  isApplication,
  setApplicationAddress,
  setApplicationSheet,
} from "../sheets/api";

export function PackageList() {
  const { data, isError } = useQuery(packagesQuery);
  if (isError) return <p className="p-4 text-sm text-red-600">Could not load review packages.</p>;
  if (!data) return <Loading className="p-4" />;
  return (
    <nav className="h-full overflow-y-auto p-2">
      <h2 className="px-2 pt-2 pb-1 text-xs font-semibold tracking-wide text-slate-500 uppercase">To review</h2>
      {data.length === 0 && (
        <p className="px-2 py-3 text-sm text-slate-500">
          Nothing to review. Agents describe what they hand over in a <code>review.yaml</code>.
        </p>
      )}
      <ul>
        {data.map((p) => (
          <li key={p.path}>
            <Link
              to="/reviews/$"
              params={{ _splat: p.path }}
              className="flex gap-2 rounded-lg px-2 py-2 text-sm hover:bg-slate-100 dark:hover:bg-slate-800"
              activeProps={{ className: "bg-accent-50 dark:bg-accent-950/40" }}
            >
              {p.error ? <TriangleAlert className="mt-0.5 size-4 shrink-0 text-amber-500" /> : <FileText className="mt-0.5 size-4 shrink-0 text-slate-400" />}
              <span className="min-w-0">
                <span className="block truncate font-medium">{p.title}</span>
                <span className="block text-xs text-slate-500">
                  {p.error
                    ? p.error
                    : p.frozen
                      ? `Sent ${p.frozen} · ${plural(p.documents, "document")}`
                      : `${plural(p.documents, "document")} · ${formatTime(p.modified)}`}
                </span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** Which project sheet goes out with an application; fixed once it was sent. */
function SheetChoice({ folder }: { folder: string }) {
  const queryClient = useQueryClient();
  const { data } = useQuery(applicationSheetQuery(folder));
  const choose = useMutation({
    mutationFn: (sheet: string) => setApplicationSheet(folder, sheet),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["sheets", "application", folder] }),
  });
  if (!data) return null;
  if (data.sent) {
    const sheet = data.sent.sheet;
    return <span className="text-xs text-slate-500">Project sheet: {sheet ? `${sheet.slug} v${sheet.version}` : "none"}</span>;
  }
  return (
    <label className="flex items-center gap-1.5 text-xs text-slate-500" title="The project sheet that goes out with this application">
      Project sheet
      <Select value={data.sheet} disabled={choose.isPending} onChange={(e) => choose.mutate(e.target.value)}>
        {data.options.map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </Select>
    </label>
  );
}

/** The sender address in the headers of an application's documents; fixed once it was sent. */
function AddressChoice({ folder }: { folder: string }) {
  const queryClient = useQueryClient();
  const { data } = useQuery(applicationAddressQuery(folder));
  const choose = useMutation({
    mutationFn: (address: string) => setApplicationAddress(folder, address),
    onSuccess: (next) => queryClient.setQueryData(applicationAddressQuery(folder).queryKey, next),
  });
  if (!data || data.options.length === 0) return null;
  const chosen = data.options.find((o) => o.key === data.address);
  if (data.sent) return <span className="text-xs text-slate-500">Sender address: {chosen?.label ?? "–"}</span>;
  return (
    <label className="flex items-center gap-1.5 text-xs text-slate-500" title={chosen ? `${chosen.street}, ${chosen.city}` : undefined}>
      Sender address
      <Select value={data.address} disabled={choose.isPending} onChange={(e) => choose.mutate(e.target.value)}>
        {data.options.map((o) => (
          <option key={o.key} value={o.key}>
            {o.label}
          </option>
        ))}
      </Select>
    </label>
  );
}

export function ReviewPage({ path }: { path: string }) {
  const pkg = useQuery(packageQuery(path));
  const queryClient = useQueryClient();
  const [active, setActive] = useState(0);
  const [sent, setSent] = useState<SendResult | null>(null);
  // two pairs wrote this application: compare the candidates, then work on the chosen one
  const candidates = useQuery({ ...candidatesQuery(path), enabled: isApplicationFolder(path) });
  const [picked, setPicked] = useState<"compare" | "edit" | null>(null);
  const send = useMutation({
    mutationFn: () => sendFeedback(path),
    onSuccess: (result) => setSent(result),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["reviews"] }),
  });
  if (pkg.isError) return <p className="p-6 text-slate-500">This review package does not exist (anymore).</p>;
  if (!pkg.data) return <Loading className="p-6" />;
  if (isApplicationFolder(path) && candidates.isPending) return <Loading className="p-6" />;
  const docs = pkg.data.documents;
  const doc = docs[Math.min(active, docs.length - 1)];
  const both = candidates.data?.compare ? candidates.data : null;
  const mode = both ? (picked ?? startMode(both)) : "edit";
  const ticket = pkg.data.ticket ? ticketUrl(pkg.data.ticket) : null;
  const pending = pendingComments(docs);
  const confirmSend = () => {
    const text =
      `Send ${plural(pending, "comment")} (your edits included) to ${pkg.data.ticket}?\n\n` +
      "The drafts are sealed and can no longer change. The ticket stays where it is: " +
      "move it back to the agent's column when it should rework the documents.";
    if (window.confirm(text)) send.mutate();
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 px-4 pt-2 dark:border-slate-800">
        <Link to="/reviews" className="-ml-1 rounded-md p-1.5 text-slate-500 md:hidden" aria-label="Back to the list">
          <ArrowLeft className="size-5" />
        </Link>
        <h1 className="min-w-0 flex-1 truncate font-medium">{pkg.data.title}</h1>
        {ticket && (
          <a href={ticket} target="_blank" rel="noreferrer" className={`${buttonClass("ghost")}`}>
            {pkg.data.ticket} <ExternalLink className="size-3.5" />
          </a>
        )}
        {both && (
          <Segmented
            label="View"
            value={mode}
            onChange={setPicked}
            options={[
              { id: "compare", label: "Compare" },
              {
                id: "edit",
                label: "Edit",
                disabled: !both.chosen,
                title: both.chosen ? `Work on candidate ${both.chosen}` : "Choose a candidate first",
              },
            ]}
          />
        )}
        {candidates.data?.sent && <OutcomeChoice state={candidates.data} />}
        {isApplication(path) && <AddressChoice folder={path} />}
        {isApplication(path) && <SheetChoice folder={path} />}
        {pkg.data.frozen && (
          <span
            className="rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
            title="The PDFs were stored when this was sent; agents no longer rewrite it."
          >
            Sent {pkg.data.frozen} · frozen
          </span>
        )}
        {pkg.data.ticket && !pkg.data.frozen && (
          <button
            onClick={confirmSend}
            disabled={pending === 0 || send.isPending}
            className={`${buttonClass("primary")}`}
            title={pending === 0 ? "Add comments to the documents first" : "Post all comments and edits to the ticket"}
          >
            <Send className="size-4" /> {send.isPending ? "Sending…" : `Send feedback${pending ? ` (${pending})` : ""}`}
          </button>
        )}
        {send.isError && <p className="w-full text-sm text-red-600">Could not send: {errorText(send.error)}</p>}
        {sent && (
          <div className="flex w-full items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200">
            <Check className="size-4 shrink-0" />
            <span className="flex-1">
              Sent {plural(sent.comments, "comment")} to{" "}
              {sent.url ? (
                <a href={sent.url} target="_blank" rel="noreferrer" className="underline">
                  {sent.ticket}
                </a>
              ) : (
                sent.ticket
              )}
              . Move the ticket back to the agent when it should rework the documents.
            </span>
            <button onClick={() => setSent(null)} aria-label="Close">
              <X className="size-4" />
            </button>
          </div>
        )}
        <nav className={`flex w-full gap-1 overflow-x-auto ${mode === "compare" ? "hidden" : ""}`} role="tablist">
          {docs.map((d) => (
            <button
              key={d.index}
              role="tab"
              aria-selected={d.index === doc.index}
              onClick={() => setActive(d.index)}
              className={`border-b-2 px-3 py-2 text-sm whitespace-nowrap ${
                d.index === doc.index
                  ? "border-accent-600 font-medium text-accent-700 dark:text-accent-300"
                  : "border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
              }`}
            >
              {d.label}
              {d.rounds.some((r) => r.editable) && <span className="ml-1 text-xs text-accent-600">●</span>}
            </button>
          ))}
        </nav>
      </div>
      <div className="min-h-0 flex-1">
        {both && mode === "compare" ? (
          <CandidateCompare key={path} state={both} onChosen={() => setPicked("edit")} />
        ) : (
          <DocumentReview key={`${path}#${doc.index}`} path={path} doc={doc} />
        )}
      </div>
    </div>
  );
}

function DocumentReview({ path, doc }: { path: string; doc: ReviewDocument }) {
  const api = useMemo(() => roundsApi(path, doc.index, doc.input_sha256 || undefined), [path, doc.index, doc.input_sha256]);
  const pdf = doc.view === "pdf" || doc.view === "pdf-generated";
  if (!doc.exists) return <p className="p-6 text-slate-500">The file {doc.source} is missing.</p>;
  return (
    <ReviewPane
      content={doc.content}
      path={doc.source}
      rounds={doc.rounds}
      api={api}
      canReview
      title={<span className="text-xs">{doc.source}</span>}
      blocks={doc.blocks}
      previewLabel={pdf ? "PDF" : "View"}
      preview={doc.view === "none" ? undefined : (ctx) => <Preview path={path} doc={doc} ctx={ctx} />}
    />
  );
}

function Preview({ path, doc, ctx }: { path: string; doc: ReviewDocument; ctx: PreviewContext }) {
  const tree = useQuery(treeQuery);
  const files = useMemo(() => (tree.data ? flattenFiles(tree.data) : []), [tree.data]);
  // generated views of an application also change with its sender address
  const address = useQuery({ ...applicationAddressQuery(path), enabled: isApplication(path) });
  // a generated PDF stays as it is while the text is edited; it is made again on request
  const [shown, setShown] = useState({ input: doc.input_sha256, count: 0 });
  if (doc.view === "none") return null;
  if (doc.view === "markdown") {
    return (
      <div className="h-full overflow-y-auto bg-slate-50 p-6 dark:bg-slate-900">
        <MarkdownView content={doc.content} path={doc.source} files={files} />
      </div>
    );
  }
  // PDFs (stored or generated on request), with comments on areas of the pages
  const version = `${(shown.input || doc.sha256).slice(0, 12)}.${shown.count}.${address.data?.address ?? ""}`;
  const view = <PdfView url={viewUrl(path, doc.index, version)} title={`${doc.label} – view`} {...ctx} />;
  if (doc.view !== "pdf-generated") return view;
  const changed = doc.input_sha256 !== shown.input;
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div
        className={`flex items-center gap-2 border-b px-3 py-1 text-xs ${
          changed
            ? "border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200"
            : "border-slate-200 text-slate-400 dark:border-slate-800"
        }`}
      >
        <span className="min-w-0 flex-1 truncate">{changed ? "The text changed since this PDF was made." : "PDF made from the current text."}</span>
        <button
          onClick={() => setShown({ input: doc.input_sha256, count: shown.count + 1 })}
          className={buttonClass(changed ? "primary" : "ghost", "sm")}
          title="Make the PDF again from the current text"
        >
          <RefreshCw className="size-3.5" /> Refresh PDF
        </button>
      </div>
      <div className="min-h-0 flex-1">{view}</div>
    </div>
  );
}
