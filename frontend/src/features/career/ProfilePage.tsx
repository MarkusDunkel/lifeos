/**
 * The profile loop: one job profile – the skills as the owner weighted them – against what
 * the postings of that profile really ask for, with findings to accept or dismiss.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowLeft, Check, Compass, FileText, Send, Undo2, X } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Card, KEEP_DRAWER, Notice, Page, PageHeader, QueryState, SectionTitle, Stat, type Tone } from "../../components/ui";
import { PostingDrawer } from "../jobsearch/posting";
import { type Reality, type RealityProfile, type RealitySkill, realityQuery, sendFindings, setFinding, type TierName } from "./api";

const TIER: Record<TierName, { label: string; hint: string }> = {
  yes: { label: "Your applications", hint: "postings you started an application to (and your yes from the former review)" },
  ai: { label: "AI: apply or maybe", hint: "all postings the AI rated apply or maybe for this profile" },
  market: { label: "All good fits", hint: "all reachable postings with a good prefilter fit; keywords only, no importance" },
};

const VERDICT: Record<string, { label: string; tone: Tone; what: (s: RealitySkill) => string }> = {
  missing: { label: "missing", tone: "error", what: (s) => `Add as ${s.proposed}` },
  underrated: { label: "underrated", tone: "warn", what: (s) => `Raise from ${s.share} to ${s.proposed}` },
  overrated: { label: "overrated", tone: "accent", what: (s) => `Lower from ${s.share} to ${s.proposed}` },
  unused: { label: "never asked for", tone: "neutral", what: () => "Remove from the profile" },
};

const SHARE_STYLE = {
  core: "font-semibold text-slate-900 dark:text-slate-100",
  secondary: "text-slate-700 dark:text-slate-200",
  edge: "text-slate-500",
} as const;

const pct = (v: number) => `${Math.round(v * 100)} %`;

/** How strongly the postings ask for a skill: the bar is the demand (must counts fully). */
function Demand({ skill, tier, postings }: { skill: RealitySkill; tier: TierName; postings: number }) {
  const t = skill.tiers[tier];
  if (postings === 0) return <span className="text-xs text-slate-400">–</span>;
  return (
    <div className="flex items-center gap-2" title={`${t.count} of ${postings} postings${tier === "market" ? "" : `, ${t.must} as a must`}`}>
      <div className="h-2 w-20 shrink-0 rounded-r bg-slate-100 dark:bg-slate-800">
        <div className="h-full rounded-r bg-[#257de0] dark:bg-[#338ced]" style={{ width: `${Math.min(100, Math.round((tier === "market" ? t.count / postings : t.demand) * 100))}%` }} />
      </div>
      <span className="text-xs tabular-nums text-slate-600 dark:text-slate-300">
        {t.count}/{postings}
      </span>
    </div>
  );
}

function Sparkline({ history }: { history: { day: string; value: number }[] }) {
  if (history.length < 2) return null;
  const w = 120;
  const h = 28;
  const pts = history.map((p, i) => `${(i * w) / (history.length - 1)},${h - 2 - p.value * (h - 4)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-7 w-30" role="img" aria-label={`Coverage from ${history[0].day} to ${history.at(-1)?.day}`}>
      <polyline points={pts} fill="none" strokeWidth={2} className="stroke-[#257de0] dark:stroke-[#338ced]" strokeLinejoin="round" />
    </svg>
  );
}

function Finding({ skill, profile, titles, onOpen }: { skill: RealitySkill; profile: RealityProfile; titles: Reality["titles"]; onOpen: (key: string) => void }) {
  const queryClient = useQueryClient();
  const set = useMutation({
    mutationFn: (status: "open" | "accepted" | "dismissed") => setFinding(skill.finding ?? "", status),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["career", "reality"] }),
  });
  const v = VERDICT[skill.verdict];
  const t = skill.tiers[profile.basis];
  const postings = profile.evidence[profile.basis];
  return (
    <li className="space-y-1.5 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{skill.name}</span>
        <Badge tone={v.tone}>{v.label}</Badge>
        <span className="text-sm text-slate-600 dark:text-slate-300">{v.what(skill)}</span>
        <span className="ml-auto flex flex-wrap items-center gap-2">
          {skill.status === "open" && (
            <>
              <Button size="sm" variant="primary" icon={Check} loading={set.isPending} onClick={() => set.mutate("accepted")}>
                Accept
              </Button>
              <Button size="sm" icon={X} onClick={() => set.mutate("dismissed")}>
                Dismiss
              </Button>
            </>
          )}
          {skill.status === "accepted" && <Badge tone="ok">accepted – not sent yet</Badge>}
          {skill.status === "sent" && <Badge tone="ai">sent to the profile designer</Badge>}
          {skill.status === "dismissed" && <Badge>dismissed</Badge>}
          {(skill.status === "accepted" || skill.status === "dismissed") && (
            <Button size="sm" variant="ghost" icon={Undo2} onClick={() => set.mutate("open")}>
              Undo
            </Button>
          )}
        </span>
      </div>
      <p className="text-xs text-slate-500">
        Asked for in {t.count} of {postings} postings ({TIER[profile.basis].label.toLowerCase()}), {t.must} as a must
        {profile.evidence.market > 0 && ` · named in ${skill.tiers.market.count} of ${profile.evidence.market} good fits overall`}
      </p>
      {skill.postings.length > 0 && (
        <div className="flex flex-wrap gap-1" {...KEEP_DRAWER}>
          {skill.postings.map((key) => (
            <button
              key={key}
              onClick={() => onOpen(key)}
              className="max-w-64 truncate rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
            >
              {titles[key] ?? key}
            </button>
          ))}
        </div>
      )}
    </li>
  );
}

export function ProfilePage({ slug }: { slug: string }) {
  const queryClient = useQueryClient();
  const reality = useQuery(realityQuery);
  const [open, setOpen] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const send = useMutation({
    mutationFn: () => sendFindings(slug),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["career", "reality"] }),
  });
  const r = reality.data;
  const p = r?.profiles.find((x) => x.slug === slug);
  const back = (
    <Link to="/career" className="inline-flex items-center gap-1 text-sm text-accent-700 hover:underline dark:text-accent-300">
      <ArrowLeft className="size-4" /> All profiles
    </Link>
  );
  if (!r) {
    return (
      <Page width="lg">
        {back}
        <QueryState query={reality} rows={6} what="the profile" />
      </Page>
    );
  }
  if (!p) {
    return (
      <Page width="lg">
        {back}
        <Notice tone="warn">This profile is not active (only active profiles are compared with the postings).</Notice>
      </Page>
    );
  }
  const findings = p.skills.filter((s) => s.finding && (showAll || s.status !== "dismissed"));
  const dismissed = p.skills.filter((s) => s.finding && s.status === "dismissed").length;
  const mine = p.skills.filter((s) => s.share);
  const tiers = (["yes", "ai", "market"] as TierName[]).filter((t) => t === p.basis || p.evidence[t] > 0);
  const basisCount = p.evidence[p.basis];
  return (
    <Page width="lg">
      {back}
      <PageHeader
        icon={Compass}
        title={p.title}
        subtitle="Left: the skills as you weighted them. Right: how often and how strongly the postings of this profile ask for them. Accepted findings go to the profile designer, which changes the profile."
        actions={
          <Link to="/reviews/$" params={{ _splat: p.path }} className="inline-flex items-center gap-1 text-sm text-accent-700 hover:underline dark:text-accent-300">
            <FileText className="size-4" /> Open the document
          </Link>
        }
      />
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat
          label="Coverage"
          value={p.coverage === null ? "–" : pct(p.coverage)}
          sub={<Sparkline history={p.coverageHistory} />}
          title="How much of what the postings ask for (weighted by importance) the profile lists"
        />
        {(["yes", "ai", "market"] as TierName[]).map((t) => (
          <Stat key={t} label={TIER[t].label} value={p.evidence[t]} sub={t === p.basis ? "basis of the findings" : "postings"} title={TIER[t].hint} />
        ))}
      </div>
      {p.hint && (
        <Notice tone="warn">
          Only {basisCount} posting{basisCount === 1 ? "" : "s"} so far (under {r.minPostings}): what follows is a hint, not a finding. It shows only what
          postings do ask for – that a skill is rarely asked for cannot be read from a handful.
          {r.waiting > 0 && ` The skills of ${r.waiting} more assessed posting(s) are still being read.`}
        </Notice>
      )}

      <Card>
        <SectionTitle
          hint={`Based on ${basisCount} posting(s): ${TIER[p.basis].hint}.`}
          actions={
            p.accepted > 0 && (
              <Button variant="primary" size="sm" icon={Send} loading={send.isPending} onClick={() => send.mutate()}>
                Send {p.accepted} to the profile designer
              </Button>
            )
          }
        >
          What to sharpen
        </SectionTitle>
        {send.error && <Notice tone="error">{send.error.message}</Notice>}
        {send.data && (
          <Notice tone="ok">
            {send.data.sent} finding(s) sent as review comments
            {send.data.url && (
              <>
                {" "}
                to{" "}
                <a href={send.data.url} target="_blank" rel="noopener noreferrer" className="underline">
                  {send.data.ticket}
                </a>
              </>
            )}
            . Move the ticket back to the profile designer to have the profile reworked.
          </Notice>
        )}
        {findings.length === 0 ? (
          <p className="text-sm text-slate-500">
            {basisCount === 0 ? "No postings for this profile yet." : "Nothing to sharpen: the profile matches what the postings ask for."}
          </p>
        ) : (
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">
            {findings.map((s) => (
              <Finding key={s.finding} skill={s} profile={p} titles={r.titles} onOpen={setOpen} />
            ))}
          </ul>
        )}
        {dismissed > 0 && (
          <Button size="sm" variant="ghost" onClick={() => setShowAll(!showAll)}>
            {showAll ? "Hide dismissed" : `Show ${dismissed} dismissed`}
          </Button>
        )}
      </Card>

      <Card>
        <SectionTitle hint="Every skill of the profile. The bar is the demand: a must counts fully, a should partly, a nice-to-have little.">
          My profile against reality
        </SectionTitle>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-slate-500">
                <th className="py-1 pr-3 font-normal">Skill</th>
                <th className="px-2 py-1 font-normal">My share</th>
                {tiers.map((t) => (
                  <th key={t} className="px-2 py-1 font-normal" title={TIER[t].hint}>
                    {TIER[t].label} ({p.evidence[t]})
                  </th>
                ))}
                <th className="px-2 py-1 font-normal" />
              </tr>
            </thead>
            <tbody>
              {mine.map((s) => (
                <tr key={s.key} className="border-t border-slate-100 dark:border-slate-800">
                  <td className={`py-1.5 pr-3 ${s.share ? SHARE_STYLE[s.share] : ""}`}>{s.name}</td>
                  <td className="px-2 py-1.5 text-xs">{s.share}</td>
                  {tiers.map((t) => (
                    <td key={t} className="px-2 py-1.5">
                      <Demand skill={s} tier={t} postings={p.evidence[t]} />
                    </td>
                  ))}
                  <td className="px-2 py-1.5">{VERDICT[s.verdict] && <Badge tone={VERDICT[s.verdict].tone}>{VERDICT[s.verdict].label}</Badge>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="text-xs text-slate-500">
          Spellings that mean the same skill can be joined in <code>{r.skillNamesFile}</code> and in the synonyms of the overview.
        </p>
      </Card>
      {open && <PostingDrawer postingKey={open} onClose={() => setOpen(null)} />}
    </Page>
  );
}
