import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { BookOpen, Workflow } from "lucide-react";
import { Badge, Card, Drawer, KEEP_DRAWER, Notice, Page, PageHeader, QueryState } from "../../components/ui";
import { formatAgo } from "../../lib/time";
import { pipelineQuery } from "./api";
import type { Pipeline, PipelineRow } from "./api";
import { Block } from "./Block";
import { CIRCLE, CircleModal } from "./CircleModal";
import { ContractChip } from "./ContractChip";
import { definitionsQuery, docLink } from "./definitions";
import { RowGraph } from "./Graph";
import { BlockPanel, ContractDetails, ContractList } from "./Panel";

/** What is open: a block, a contract's list, one contract of one application, a run of the circle. */
export type RoomSearch = { process?: string; block?: string; contract?: string; ticket?: number; run?: number; step?: number };

export function RoomPage({ search, onSearch }: { search: RoomSearch; onSearch: (next: RoomSearch) => void }) {
  const query = useQuery(pipelineQuery);
  const defs = useQuery(definitionsQuery).data;
  const data = query.data;
  const index = docLink(defs?.index);
  const inside = search.process === CIRCLE;
  const waiting = (data?.rows?.flatMap((r) => r.nodes) ?? data?.nodes ?? []).find((n) => n.id === search.block)?.waiting ?? undefined;
  return (
    <Page width="xl">
      <PageHeader
        icon={Workflow}
        title="Control Room v2"
        subtitle="Blocks hand their work over in contracts, one contract between two blocks. Everything shown here is written in the vault; click a block or a contract to read it."
        actions={
          <>
            {index && (
              <Link to="/knowledge/$" params={{ _splat: index }} className="inline-flex items-center gap-1 text-sm text-slate-500 underline">
                <BookOpen className="size-4" /> Definitions in Knowledge
              </Link>
            )}
            <Link to="/control" className="text-sm text-slate-500 underline">
              Old control room
            </Link>
          </>
        }
      />
      {(defs?.problems.length ?? 0) > 0 && (
        <Notice tone="warn">Some definition files in the vault cannot be used; their starter versions apply: {defs?.problems.join("; ")}</Notice>
      )}
      {!data ? (
        <QueryState query={query} what="the pipeline" />
      ) : (
        <PipelineCard
          data={data}
          search={search}
          onContract={(contract) => onSearch({ contract })}
          onBlock={(block, hasInside) => onSearch(hasInside && data.circleEnabled ? { process: block } : { block })}
        />
      )}
      {inside && <CircleModal search={search} onSearch={onSearch} />}
      {!inside && (search.contract || search.block) && (
        <Drawer label={search.contract ? `Contract ${search.contract}` : "Block"} onClose={() => onSearch({})}>
          {search.contract && search.ticket ? (
            <ContractDetails
              contract={search.contract}
              ticket={search.ticket}
              onBack={() => onSearch({ contract: search.contract })}
              onRun={(run) => onSearch({ process: CIRCLE, run })}
            />
          ) : search.contract ? (
            <ContractList contract={search.contract} onOpen={(ticket) => onSearch({ contract: search.contract, ticket })} />
          ) : (
            <BlockPanel
              block={search.block ?? ""}
              waiting={waiting}
              states={Object.fromEntries((data?.contracts ?? []).map((c) => [c.id, { status: c.status }]))}
              onContract={(contract) => onSearch({ contract })}
              onInside={data?.circleEnabled ? () => onSearch({ process: search.block }) : undefined}
            />
          )}
        </Drawer>
      )}
    </Page>
  );
}

function PipelineCard({
  data,
  search,
  onContract,
  onBlock,
}: {
  data: Pipeline;
  search: RoomSearch;
  onContract: (id: string) => void;
  onBlock: (id: string, inside: boolean) => void;
}) {
  const rows = data.rows?.length ? data.rows : [{ process: data.process, label: "Applications", nodes: data.nodes, links: data.links }];
  return (
    <Card className="space-y-6" {...KEEP_DRAWER}>
      {rows.map((row) => (
        <ChainRow key={row.process} row={row} data={data} search={search} onContract={onContract} onBlock={onBlock} />
      ))}
    </Card>
  );
}

/** One chain: its blocks in a row, the contracts between them. */
function ChainRow({
  row,
  data,
  search,
  onContract,
  onBlock,
}: {
  row: PipelineRow;
  data: Pipeline;
  search: RoomSearch;
  onContract: (id: string) => void;
  onBlock: (id: string, inside: boolean) => void;
}) {
  const applications = row.process === "applications";
  const between = (from: string, to: string) =>
    (row.links.find((l) => l.from === from && l.to === to)?.contracts ?? []).map((id) => {
      const c = data.contracts.find((x) => x.id === id);
      if (!c) return null;
      const daily = c.subject === "day";
      return (
        <ContractChip
          key={id}
          id={id}
          code={c.code}
          label={c.label}
          status={c.status}
          counts={daily ? undefined : c.counts}
          detail={daily ? c.note || undefined : undefined}
          selected={search.contract === id}
          onOpen={() => onContract(id)}
        />
      );
    });
  const newest = data.contracts
    .filter((c) => c.subject === "day" && row.links.some((l) => l.contracts.includes(c.id)))
    .map((c) => c.day ?? "")
    .filter(Boolean)
    .sort()
    .at(-1);
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-base font-semibold">{row.label}</h2>
        {applications ? (
          <>
            <Badge>{data.applications} under way</Badge>
            {!data.circleEnabled && <Badge tone="warn">circle switched off</Badge>}
            <span className="ml-auto text-xs text-slate-400">checked {formatAgo(data.checkedAt)}</span>
          </>
        ) : (
          <>
            <Badge>checked once a day</Badge>
            {newest && <span className="ml-auto text-xs text-slate-400">day {newest}</span>}
          </>
        )}
      </div>
      {applications && !data.circleEnabled && (
        <Notice tone="accent">
          The application circle is switched off: tickets in Active go to the application writer as before, and the contracts around the
          circle stay grey.
        </Notice>
      )}
      <RowGraph
        blocks={row.nodes.map((node) => ({
          id: node.id,
          node: (
            <Block
              id={node.id}
              label={node.label}
              kind={node.kind}
              status={node.status}
              note={node.elsewhere ? "in the row below" : node.waiting ? `${node.waiting} waiting` : undefined}
              selected={search.block === node.id}
              onOpen={() => onBlock(node.id, Boolean(node.inside))}
            />
          ),
        }))}
        between={between}
      />
    </section>
  );
}
