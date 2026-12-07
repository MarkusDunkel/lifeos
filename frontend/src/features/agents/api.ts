import { queryOptions } from "@tanstack/react-query";
import { client, type Schemas, unwrap } from "../../api/client";

export type AgentSummary = Schemas["AgentSummaryOut"];
export type Billing = AgentSummary["billing"];
export type AgentQuota = Schemas["AgentQuotaOut"];

export const BILLING_LABELS: Record<Billing, { label: string; hint: string }> = {
  subscription: { label: "Subscription", hint: "Claude Code on your plan, no extra cost" },
  api: { label: "API", hint: "billed per token, capped by the agent's budget" },
};

export const agentsQuery = queryOptions({
  queryKey: ["agents"],
  queryFn: () => unwrap(client.GET("/api/agents")),
});

export const setBilling = (agent: AgentSummary, billing: Billing) =>
  unwrap(
    client.PUT("/api/agents/{name}/billing", {
      params: { path: { name: agent.name } },
      body: { billing, revision: agent.revision },
    }),
  );

/** The numbers above the cards: everything the agents did today. */
export function totals(agents: AgentSummary[]): { tokens: number; usd: number; runs: number; exhausted: number } {
  return agents.reduce(
    (sum, a) => ({
      tokens: sum.tokens + (a.quota?.tokensToday ?? 0),
      usd: sum.usd + (a.quota?.usdToday ?? 0),
      runs: sum.runs + (a.quota?.runsToday ?? 0),
      exhausted: sum.exhausted + (a.quota?.exhausted ? 1 : 0),
    }),
    { tokens: 0, usd: 0, runs: 0, exhausted: 0 },
  );
}

/** Teammates that take tickets on a board vs. agents a process calls. */
export const onBoard = (a: AgentSummary) => a.runner === "workflow";

export type SparkBar = { x: number; y: number; width: number; height: number; value: number };

/**
 * Bars of a small chart without axes: one per value, scaled to the largest one. A day with
 * tokens always shows at least a sliver; a day without stays empty.
 */
export function sparkBars(values: number[], width: number, height: number, gap = 2): SparkBar[] {
  if (values.length === 0) return [];
  const max = Math.max(...values, 0);
  const slot = width / values.length;
  return values.map((value, i) => {
    const h = max > 0 && value > 0 ? Math.max(1.5, (value / max) * height) : 0;
    return { x: i * slot + gap / 2, y: height - h, width: Math.max(1, slot - gap), height: h, value };
  });
}
