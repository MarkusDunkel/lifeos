import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Download, ExternalLink, Send, Upload } from "lucide-react";
import { type ReactNode, useRef, useState } from "react";
import { Badge, Button, buttonClass, Card, EmptyState, Notice, Page, PageHeader, QueryState, SectionTitle, Segmented } from "../../components/ui";
import { applyLink, CERTIFICATES_URL, contents, downloadApplication, type FactStatus, type Mode, MODES, type SentFact, type SentItem, type SentOverview, sentQuery, setMode, STATUS, uploadCertificates } from "./api";

const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));

/** Many job portals refuse a larger file. */
const PORTAL_LIMIT = 2_000_000;
const megabytes = (bytes: number) => `${(bytes / 1_000_000).toFixed(1)} MB`;

/** One line of the settings card: a label, its explanation, the controls on the right. */
function Setting({ label, hint, children }: { label: string; hint: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      <div className="min-w-0 flex-1 basis-64 text-sm">
        <div className="font-medium">{label}</div>
        <div className="text-slate-500">{hint}</div>
      </div>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
  );
}

function CertificatesSetting() {
  const { data } = useQuery(sentQuery);
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const upload = useMutation({
    mutationFn: uploadCertificates,
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["sent"] }),
  });
  const certificates = data?.certificates;
  return (
    <Setting
      label="Your certificates"
      hint={
        <>
          {certificates?.present
            ? `One PDF with ${certificates.pages} pages (${megabytes(certificates.bytes ?? 0)}), the same for every application. Scans are made smaller on upload. A copy is kept with each application when you send it.`
            : "No file yet. Upload one PDF with all your certificates; it is added to every application."}
          {(certificates?.bytes ?? 0) >= PORTAL_LIMIT && <span className="block text-amber-700 dark:text-amber-400">Many job portals take 2 MB at most; this file is larger.</span>}
          {upload.isError && <span className="block text-red-600">Upload failed: {errorText(upload.error)}</span>}
        </>
      }
    >
      {certificates?.present && (
        <a href={CERTIFICATES_URL} target="_blank" rel="noreferrer" className={buttonClass("ghost")}>
          Open <ExternalLink className="size-3.5" />
        </a>
      )}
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
      <Button variant="secondary" icon={Upload} loading={upload.isPending} onClick={() => input.current?.click()}>
        {certificates?.present ? "Replace" : "Upload"}
      </Button>
    </Setting>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="truncate">{children}</dd>
    </div>
  );
}

function StatusBadge({ status }: { status: FactStatus }) {
  if (!status) return null;
  const { label, tone, title } = STATUS[status];
  return (
    <Badge tone={tone} title={title}>
      {label}
    </Badge>
  );
}

/** A looked-up fact on its own row, in full, with the page it was taken from. */
function SourcedFact({ label, fact }: { label: string; fact: SentFact }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="break-words">{fact.text || "–"}</span>
        {fact.source && (
          <a href={fact.source} target="_blank" rel="noreferrer" className="underline">
            source
          </a>
        )}
        <StatusBadge status={fact.status} />
      </dd>
      {fact.note && <dd className="text-xs text-slate-500">{fact.note}</dd>}
    </div>
  );
}

function SentCard({ item }: { item: SentItem }) {
  const [error, setError] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const choose = useMutation({
    mutationFn: (mode: Mode) => setMode(item.folder, mode),
    onMutate: (mode) => {
      // show the choice at once; the list is read again when the server answered
      setError(null);
      queryClient.setQueryData<SentOverview>(sentQuery.queryKey, (old) =>
        old ? { ...old, items: old.items.map((i) => (i.folder === item.folder ? { ...i, mode } : i)) } : old,
      );
    },
    onError: (e) => setError(errorText(e)),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["sent"] }),
  });
  const fetchZip = useMutation({
    mutationFn: () => downloadApplication(item),
    onMutate: () => setError(null),
    onError: (e) => setError(errorText(e)),
  });
  const files = contents(item.mode, item.parts);
  const apply = applyLink(item);
  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <h3 className="truncate font-semibold">{item.company || item.name}</h3>
          <p className="truncate text-sm text-slate-600 dark:text-slate-300">{item.position}</p>
        </div>
        {apply && (
          <a href={apply.url} target="_blank" rel="noreferrer" className={buttonClass("secondary")}>
            {apply.label} <ExternalLink className="size-3.5" />
          </a>
        )}
        <Button icon={Download} loading={fetchZip.isPending} disabled={choose.isPending} onClick={() => fetchZip.mutate()}>
          Download
        </Button>
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/50">
        <span className="text-sm font-medium">PDF files</span>
        <div className="max-w-full overflow-x-auto">
          <Segmented size="sm" label={`PDF files in the download of ${item.company}`} value={item.mode} onChange={(mode) => choose.mutate(mode)} options={MODES.map((m) => ({ id: m.id, label: m.label, title: m.hint }))} />
        </div>
        <span className="flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
          {files.map((f) => (
            <Badge key={f}>{f}</Badge>
          ))}
          {item.certificates_current && (
            <Badge tone="warn" title="No certificates were kept when this was sent">
              today's certificates
            </Badge>
          )}
          {!item.parts.includes("certificates") && <Badge tone="warn">no certificates</Badge>}
        </span>
      </div>
      {item.to.apply && item.to.apply.status !== "confirmed" && (
        <p className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
          <StatusBadge status={item.to.apply.status} />
          <span>{item.to.apply.note || (item.to.apply.status === "not_found" ? "This job was not found on the company's own site." : "Check that this is the right job.")}</span>
        </p>
      )}
      <dl className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-2">
        <SourcedFact label="Postal address" fact={item.to.address} />
        <SourcedFact label="Contact person" fact={item.to.contact.text ? item.to.contact : { ...item.to.contact, text: item.salutation }} />
      </dl>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-3">
        <Fact label="Sent on">{item.sent}</Fact>
        <Fact label="Place">{item.place || "–"}</Fact>
        <Fact label="Project sheet">
          {item.sheet ? (
            <Link to="/sheets/$slug" params={{ slug: item.sheet.slug }} className="underline">
              {item.sheet.slug} v{item.sheet.version}
            </Link>
          ) : (
            "none"
          )}
        </Fact>
      </dl>
      <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
        <span className="flex-1" />
        {item.ticket && (
          <a href={item.ticket} target="_blank" rel="noreferrer" className="underline">
            Ticket
          </a>
        )}
        {item.posting_url && (
          <a href={item.posting_url} target="_blank" rel="noreferrer" className="underline">
            Posting
          </a>
        )}
        <Link to="/reviews/$" params={{ _splat: item.folder }} className="underline">
          Documents
        </Link>
      </div>
      {error && <Notice tone="error">Download failed: {error}</Notice>}
    </Card>
  );
}

export function SendPage() {
  const query = useQuery(sentQuery);
  const items = query.data?.items ?? [];
  return (
    <Page width="lg">
      <PageHeader icon={Send} title="Sent" subtitle="Every application you sent, to download exactly as it went out." />
      <div className="space-y-8">
        <section className="space-y-3">
          <SectionTitle hint="The same file for every application.">Certificates</SectionTitle>
          <Card>
            <CertificatesSetting />
          </Card>
        </section>
        <section className="space-y-3">
          <SectionTitle hint="Choose per application how its PDFs are split, as the company's portal wants them. The download is a ZIP with one folder named like the application.">
            Sent applications{query.data ? ` (${items.length})` : ""}
          </SectionTitle>
          <QueryState query={query} what="sent applications" />
          {query.data && items.length === 0 && (
            <EmptyState icon={Send} title="Nothing sent yet">
              Move an application to Sent on the board: its documents are frozen and appear here.
            </EmptyState>
          )}
          {items.map((item) => (
            <SentCard key={item.folder} item={item} />
          ))}
        </section>
      </div>
    </Page>
  );
}
