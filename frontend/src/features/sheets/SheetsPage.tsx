import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ArrowLeft, Download, ExternalLink, FileText, GitFork, MessageSquare, Star, Stamp } from "lucide-react";
import { useState } from "react";
import { Badge, Button, buttonClass, Card, EmptyState, Notice, Page, PageHeader, PromptDialog, QueryState, SectionTitle } from "../../components/ui";
import { fork, pdfUrl, publish, setDefault, type Sheet, sheetQuery, sheetsQuery } from "./api";

const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));

function state(sheet: Sheet): string {
  if (sheet.latest === null) return "not published yet";
  return sheet.changed ? `v${sheet.latest}, with unpublished changes` : `v${sheet.latest}`;
}

export function SheetsPage() {
  const query = useQuery(sheetsQuery);
  const sheets = query.data ?? [];
  return (
    <Page width="lg">
      <PageHeader icon={FileText} title="Project sheets" subtitle="One-page overviews that go out with an application. Each sheet has versions; a sent application keeps the version it went out with." />
      <QueryState query={query} what="project sheets" />
      {query.data && sheets.length === 0 && (
        <EmptyState icon={FileText} title="No project sheet yet">
          A sheet is a folder in the vault under Career/Project-Sheets with a sheet.typ.
        </EmptyState>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        {sheets.map((sheet) => (
          <Link key={sheet.slug} to="/sheets/$slug" params={{ slug: sheet.slug }} className="block">
            <Card className="h-full space-y-2 transition hover:border-accent-400">
              <div className="flex items-start gap-2">
                <h2 className="min-w-0 flex-1 font-semibold">{sheet.title}</h2>
                {sheet.default && <Badge tone="accent">default</Badge>}
              </div>
              {sheet.focus && <p className="text-sm text-slate-600 dark:text-slate-300">{sheet.focus}</p>}
              <p className="text-xs text-slate-500">
                {state(sheet)}
                {sheet.forked_from && ` · forked from ${sheet.forked_from.slug}${sheet.forked_from.version ? ` v${sheet.forked_from.version}` : ""}`}
              </p>
            </Card>
          </Link>
        ))}
      </div>
    </Page>
  );
}

export function SheetPage({ slug }: { slug: string }) {
  const query = useQuery(sheetQuery(slug));
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [dialog, setDialog] = useState<"publish" | "fork" | null>(null);
  const done = () => {
    setDialog(null);
    return queryClient.invalidateQueries({ queryKey: ["sheets"] });
  };
  const publishing = useMutation({ mutationFn: (note: string) => publish(slug, note), onSuccess: done });
  const forking = useMutation({
    mutationFn: (title: string) => fork(slug, title),
    onSuccess: async (created) => {
      await done();
      await navigate({ to: "/sheets/$slug", params: { slug: created.slug } });
    },
  });
  const defaulting = useMutation({ mutationFn: () => setDefault(slug), onSuccess: done });
  const sheet = query.data;
  return (
    <Page width="lg">
      <PageHeader
        icon={FileText}
        title={sheet?.title ?? slug}
        subtitle={sheet ? `${sheet.slug} · ${state(sheet)}` : undefined}
        actions={
          <Link to="/sheets" className={buttonClass("ghost")}>
            <ArrowLeft className="size-4" /> All sheets
          </Link>
        }
      />
      <QueryState query={query} what="this project sheet" />
      {sheet && (
        <div className="space-y-4">
          <Card className="flex flex-wrap items-center gap-2">
            <Button icon={Stamp} disabled={!sheet.changed} title={sheet.changed ? "Keep the current state as a new version" : "Nothing changed since the last version"} onClick={() => setDialog("publish")}>
              Publish version {(sheet.latest ?? 0) + 1}
            </Button>
            <Button variant="secondary" icon={GitFork} onClick={() => setDialog("fork")}>
              Fork as a new sheet
            </Button>
            <Button variant="secondary" icon={Star} disabled={sheet.default} loading={defaulting.isPending} onClick={() => defaulting.mutate()}>
              {sheet.default ? "Default sheet" : "Make default"}
            </Button>
            <span className="flex-1" />
            <Link to="/reviews/$" params={{ _splat: sheet.review }} className={buttonClass("ghost")}>
              <MessageSquare className="size-4" /> Comment in review
            </Link>
          </Card>
          {defaulting.isError && <Notice tone="error">{errorText(defaulting.error)}</Notice>}
          <p className="text-sm text-slate-500">
            The content is edited in the vault (sheet.typ), in a session or after review comments. Publishing stores the PDF of that state as a version; applications you send afterwards go out with it.
          </p>

          <section className="space-y-2">
            <SectionTitle>Versions</SectionTitle>
            {sheet.versions.length === 0 && <p className="text-sm text-slate-500">No version yet. The first one is published when you publish it here or send an application with this sheet.</p>}
            {[...sheet.versions].reverse().map((v) => (
              <Card key={v.n} className="flex flex-wrap items-center gap-3 text-sm">
                <span className="font-semibold">v{v.n}</span>
                <span className="text-slate-500">{v.date}</span>
                <span className="min-w-0 flex-1 truncate">{v.note}</span>
                {v.used_by.map((u) => (
                  <Badge key={u.name} title={`Sent ${u.sent}`}>
                    {u.company || u.name}
                  </Badge>
                ))}
                <a href={pdfUrl(slug, v.n)} target="_blank" rel="noreferrer" className={buttonClass("ghost", "sm")}>
                  Open <ExternalLink className="size-3.5" />
                </a>
                <a href={pdfUrl(slug, v.n, { download: "true" })} className={buttonClass("ghost", "sm")}>
                  <Download className="size-3.5" /> PDF
                </a>
              </Card>
            ))}
          </section>

          <section className="space-y-2">
            <SectionTitle
              actions={
                <a href={pdfUrl(slug, undefined, { v: sheet.source_sha.slice(0, 12) })} target="_blank" rel="noreferrer" className={buttonClass("ghost", "sm")}>
                  Open <ExternalLink className="size-3.5" />
                </a>
              }
            >
              Working copy{sheet.changed ? " (not published)" : ""}
            </SectionTitle>
            <iframe title={`${sheet.title} – working copy`} src={pdfUrl(slug, undefined, { v: sheet.source_sha.slice(0, 12) })} className="h-[80vh] w-full rounded-xl border border-slate-200 bg-white dark:border-slate-700" />
          </section>
        </div>
      )}
      {dialog === "publish" && sheet && (
        <PromptDialog
          title={`Publish version ${(sheet.latest ?? 0) + 1}`}
          fields={[{ name: "note", label: "What changed (optional)", required: false }]}
          submitLabel="Publish"
          busy={publishing.isPending}
          error={publishing.isError ? errorText(publishing.error) : null}
          onSubmit={(v) => publishing.mutate(v.note)}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog === "fork" && (
        <PromptDialog
          title="Fork as a new sheet"
          fields={[{ name: "title", label: "Title of the new sheet (e.g. Data Governance)" }]}
          submitLabel="Create"
          busy={forking.isPending}
          error={forking.isError ? errorText(forking.error) : null}
          onSubmit={(v) => forking.mutate(v.title)}
          onClose={() => setDialog(null)}
        />
      )}
    </Page>
  );
}
