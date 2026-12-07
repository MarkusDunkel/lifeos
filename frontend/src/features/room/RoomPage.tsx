import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowRight, Database, FileInput, RefreshCw, Workflow } from "lucide-react";
import { Fragment } from "react";
import { Badge, Button, Card, Drawer, Notice, Page, PageHeader, QueryState } from "../../components/ui";
import { formatAgo } from "../../lib/time";
import { pipelineQuery } from "./api";
import type { Pipeline, PipelineContract, PipelineNode } from "./api";
import { CIRCLE, CircleModal } from "./CircleModal";
import { ContractDetails, ContractList } from "./ContractPanel";
import { counters, STATUS_STYLE } from "./status";

/** What is open: a contract's list, one contract of one application, a run of the circle. */
export type RoomSearch = { process?: string; contract?: string; ticket?: number; run?: number; step?: number };

const NODE_ICON = { source: FileInput, process: Workflow, circle: RefreshCw, dataset: Database };

export function RoomPage({ search, onSearch }: { search: RoomSearch; onSearch: (next: RoomSearch) => void }) {
  const query = useQuery(pipelineQuery);
  const data = query.data;
  return (
    <Page width="xl">
      <PageHeader
        icon={Workflow}
        title="Control Room v2"
        subtitle="Processes hand their work over in contracts. A contract shows whether it was written, whether it was read, and where to start when it broke."
        actions={
          <Link to="/control" className="text-sm text-slate-500 underline">
            Old control room
          </Link>
        }
      />
      {!data ? (
        <QueryState query={query} what="the pipeline" />
      ) : (
        <PipelineCard data={data} onContract={(contract) => onSearch({ contract })} onCircle={() => onSearch({ process: CIRCLE })} />
      )}
      {search.process === CIRCLE && <CircleModal search={search} onSearch={onSearch} />}
      {search.contract && search.process !== CIRCLE && (
        <Drawer label={`Contract ${search.contract}`} onClose={() => onSearch({})}>
          {search.ticket ? (
            <ContractDetails
              contract={search.contract}
              ticket={search.ticket}
              onBack={() => onSearch({ contract: search.contract })}
              onRun={(run) => onSearch({ process: CIRCLE, run })}
            />
          ) : (
            <ContractList contract={search.contract} onOpen={(ticket) => onSearch({ contract: search.contract, ticket })} />
          )}
        </Drawer>
      )}
    </Page>
  );
}

function PipelineCard({ data, onContract, onCircle }: { data: Pipeline; onContract: (id: string) => void; onCircle: () => void }) {
  const node = (id: string) => data.nodes.find((n) => n.id === id);
  const contract = (id: string) => data.contracts.find((c) => c.id === id);
  const first = node(data.links[0]?.from ?? "");
  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-base font-semibold">Applications</h2>
        <Badge>{data.applications} under way</Badge>
        {!data.circleEnabled && <Badge tone="warn">circle switched off</Badge>}
        <span className="ml-auto text-xs text-slate-400">checked {formatAgo(data.checkedAt)}</span>
      </div>
      {!data.circleEnabled && (
        <Notice tone="accent">
          The application circle is switched off: tickets in Active go to the application writer as before, and the contracts around the
          circle stay grey.
        </Notice>
      )}
      <div className="flex flex-col items-stretch gap-2 lg:flex-row lg:items-center">
        {first && <NodeBox node={first} />}
        {data.links.map((link) => {
          const target = node(link.to);
          return (
            <Fragment key={`${link.from}-${link.to}`}>
              <div className="flex flex-row items-center justify-center gap-2 lg:flex-col">
                {link.contracts.map((id) => {
                  const c = contract(id);
                  return c ? <ContractChip key={id} contract={c} onOpen={() => onContract(id)} /> : null;
                })}
                <ArrowRight className="size-4 shrink-0 rotate-90 text-slate-300 lg:rotate-0" />
              </div>
              {target && <NodeBox node={target} onOpen={target.kind === "circle" && data.circleEnabled ? onCircle : undefined} />}
            </Fragment>
          );
        })}
      </div>
    </Card>
  );
}

function NodeBox({ node, onOpen }: { node: PipelineNode; onOpen?: () => void }) {
  const Icon = NODE_ICON[node.kind];
  const style = STATUS_STYLE[node.status];
  const body = (
    <>
      <Icon className={`size-4 shrink-0 ${node.status === "grey" ? "text-slate-400" : style.text}`} />
      <span className="text-sm font-medium">{node.label}</span>
    </>
  );
  const box = `flex min-w-0 flex-1 items-center gap-2 rounded-xl border px-3 py-3 ${node.status === "grey" ? "border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900" : style.box}`;
  if (!onOpen) return <div className={box}>{body}</div>;
  return (
    <button type="button" onClick={onOpen} className={`${box} text-left transition hover:shadow-sm`} title="Open the circle">
      {body}
    </button>
  );
}

function ContractChip({ contract, onOpen }: { contract: PipelineContract; onOpen: () => void }) {
  const style = STATUS_STYLE[contract.status];
  const shown = counters(contract.counts);
  return (
    <Button variant="secondary" size="sm" onClick={onOpen} title={`${contract.label}: ${contract.sender} → ${contract.receiver}`} className={`border ${style.box}`}>
      <span className="font-semibold">{contract.id}</span>
      {shown.map(({ status, count }) => (
        <span key={status} className="inline-flex items-center gap-1" title={STATUS_STYLE[status].label}>
          <span className={`size-2 rounded-full ${STATUS_STYLE[status].dot}`} />
          {count}
        </span>
      ))}
    </Button>
  );
}
