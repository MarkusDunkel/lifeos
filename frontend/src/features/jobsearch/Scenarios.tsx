/**
 * The living scenarios: where a job may be and how the owner would live with it. One table
 * to look them up, and the filter and the badge that carry a scenario through the pages.
 */
import { useQuery } from "@tanstack/react-query";
import { Map as MapIcon } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Button, Dialog, Select } from "../../components/ui";
import { fitOptionsQuery, type ScenarioInfo } from "./api";

const th = "px-2 py-1.5 text-left font-medium";
const td = "px-2 py-1.5 align-top";
const num = "px-2 py-1.5 text-right align-top tabular-nums";

/** "+10", "0", "−10". */
export function pointsText(points: number): string {
  return points > 0 ? `+${points}` : points < 0 ? `−${-points}` : "0";
}

export type ScenarioColumn<T extends ScenarioInfo> = { label: string; title?: string; value: (s: T) => ReactNode };

/** One row per scenario: where it holds, what to negotiate, its points, then ``extra`` columns. */
export function ScenarioTable<T extends ScenarioInfo>({ rows, extra = [] }: { rows: T[]; extra?: ScenarioColumn<T>[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="border-b border-slate-200 text-xs text-slate-500 dark:border-slate-700">
          <tr>
            <th className={th}>Scenario</th>
            <th className={th}>Where</th>
            <th className={th} title="Not a condition for a recommendation: what you want to negotiate in the interview">
              To negotiate
            </th>
            <th className={`${th} text-right`} title="Added to the fit when postings are picked for the board: a better place may outweigh a slightly better fit">
              Points
            </th>
            {extra.map((c) => (
              <th key={c.label} className={`${th} text-right`} title={c.title}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
          {rows.map((s) => (
            <tr key={s.key}>
              <td className={td}>
                <div className="font-medium">{s.label}</div>
                {s.how && <div className="text-xs text-slate-500">{s.how}</div>}
              </td>
              <td className={td}>{s.area}</td>
              <td className={td}>{s.condition || "–"}</td>
              <td className={num}>{pointsText(s.points)}</td>
              {extra.map((c) => (
                <td key={c.label} className={num}>
                  {c.value(s)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Opens the table of the scenarios, with how many online postings each holds. */
export function ScenariosButton() {
  const [open, setOpen] = useState(false);
  const scenarios = useQuery(fitOptionsQuery).data?.scenarios ?? [];
  if (scenarios.length === 0) return null;
  return (
    <>
      <Button size="sm" icon={MapIcon} onClick={() => setOpen(true)}>
        Scenarios
      </Button>
      {open && (
        <Dialog title="Living scenarios" wide onClose={() => setOpen(false)}>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Where a job may be and how you would live with it. A posting gets the first scenario of the list it lies in.
            The AI reads every posting in a scenario. For the board the points are added to the fit, and every region has a
            place of its own.
            Home office is for the interview: the AI only says no when a posting rules it out and the scenario needs it.
            Minutes are by car, one way, without traffic.
          </p>
          <ScenarioTable
            rows={scenarios}
            extra={[
              { label: "Postings", title: "Online postings in this scenario", value: (s) => s.reach },
              { label: "Pass", title: "Of these, how many passed the reading of the AI", value: (s) => s.passed },
            ]}
          />
          <p className="text-xs text-slate-500">Set in Career/Applications/Master/personal.yaml (scenarios).</p>
          <div className="flex justify-end">
            <Button size="sm" onClick={() => setOpen(false)}>
              Close
            </Button>
          </div>
        </Dialog>
      )}
    </>
  );
}

/** The filter by scenario; renders nothing when no scenarios are set up. */
export function ScenarioSelect({ value, onChange }: { value: string; onChange: (key: string) => void }) {
  const scenarios = useQuery(fitOptionsQuery).data?.scenarios ?? [];
  if (scenarios.length === 0) return null;
  return (
    <label className="flex items-center gap-2">
      Scenario
      <Select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">any</option>
        {scenarios.map((s) => (
          <option key={s.key} value={s.key}>
            {s.label}
          </option>
        ))}
      </Select>
    </label>
  );
}
