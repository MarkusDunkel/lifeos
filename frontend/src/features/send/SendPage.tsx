import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Download, ExternalLink, FileCheck, Send, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { Badge, Button, buttonClass, Card, EmptyState, Notice, Page, PageHeader, QueryState, Segmented } from "../../components/ui";
import { useStored } from "../../lib/useMediaQuery";
import { CERTIFICATES_URL, contents, downloadApplication, type Mode, MODE_IDS, MODES, type SentItem, sentQuery, uploadCertificates } from "./api";

const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));

function CertificatesCard() {
  const { data } = useQuery(sentQuery);
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const upload = useMutation({
    mutationFn: uploadCertificates,
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["sent"] }),
  });
  const certificates = data?.certificates;
  return (
    <Card className="flex flex-wrap items-center gap-3">
      <FileCheck className="size-5 shrink-0 text-slate-400" />
      <div className="min-w-0 flex-1 text-sm">
        <div className="font-medium">Certificates</div>
        <div className="text-slate-500">
          {certificates?.present
            ? `One PDF, ${certificates.pages} pages. Kept outside the vault; a copy is frozen with every application you send.`
            : "No file yet. Upload one PDF with all certificates; it stays outside the vault."}
        </div>
        {upload.isError && <div className="text-red-600">Upload failed: {errorText(upload.error)}</div>}
      </div>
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
    </Card>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="truncate">{children}</dd>
    </div>
  );
}

function SentCard({ item, mode }: { item: SentItem; mode: Mode }) {
  const [error, setError] = useState<string | null>(null);
  const fetchZip = useMutation({
    mutationFn: () => downloadApplication(item, mode),
    onMutate: () => setError(null),
    onError: (e) => setError(errorText(e)),
  });
  const files = contents(mode, item.parts);
  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <h2 className="truncate font-semibold">{item.company || item.name}</h2>
          <p className="truncate text-sm text-slate-600 dark:text-slate-300">{item.position}</p>
        </div>
        <Button icon={Download} loading={fetchZip.isPending} onClick={() => fetchZip.mutate()}>
          Download
        </Button>
      </div>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-4">
        <Fact label="Sent">{item.sent}</Fact>
        <Fact label="Place">{item.place || "–"}</Fact>
        <Fact label="Contact">{item.contact || item.salutation || "–"}</Fact>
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
        <span>ZIP:</span>
        {files.map((f) => (
          <Badge key={f}>{f}</Badge>
        ))}
        {item.certificates_current && <Badge tone="warn" title="No certificates were kept when this was sent">today's certificates</Badge>}
        {!item.parts.includes("certificates") && <Badge tone="warn">no certificates</Badge>}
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
  const [mode, setMode] = useStored<Mode>("send.mode", "bundle", MODE_IDS);
  const items = query.data?.items ?? [];
  return (
    <Page width="lg">
      <PageHeader icon={Send} title="Send" subtitle="Every application you sent, to download exactly as it went out." />
      <div className="space-y-4">
        <Card className="space-y-2">
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-sm font-medium">Files in the download</span>
            <Segmented label="Files in the download" value={mode} onChange={setMode} options={MODES.map((m) => ({ id: m.id, label: m.label, title: m.hint }))} />
          </div>
          <p className="text-sm text-slate-500">{MODES.find((m) => m.id === mode)?.hint}. The ZIP holds one folder named like the application.</p>
        </Card>
        <CertificatesCard />
        <QueryState query={query} what="sent applications" />
        {query.data && items.length === 0 && (
          <EmptyState icon={Send} title="Nothing sent yet">
            Move an application to Sent on the board: its documents are frozen and appear here.
          </EmptyState>
        )}
        {items.map((item) => (
          <SentCard key={item.folder} item={item} mode={mode} />
        ))}
      </div>
    </Page>
  );
}
