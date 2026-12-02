import { useQuery } from "@tanstack/react-query";
import { NotebookPen } from "lucide-react";
import { journalQuery } from "./api";
import { Badge, Card, EmptyState, QueryState } from "../../components/ui";

/** The journal so far, newest first, with the scales side by side. */
export function JournalTab() {
  const data = useQuery(journalQuery);
  if (!data.data) return <QueryState query={data} />;
  const entries = [...data.data].reverse();
  if (!entries.length) {
    return (
      <EmptyState icon={NotebookPen} title="No journal entries yet">
        Write one on the Evening tab.
      </EmptyState>
    );
  }
  return (
    <Card padded={false} className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="bg-slate-50 text-left text-xs text-slate-500 dark:bg-slate-900">
          <tr>
            <th className="px-3 py-2">Day</th>
            <th className="px-2 py-2 text-right">Mood</th>
            <th className="px-2 py-2 text-right">Energy</th>
            <th className="px-2 py-2">Complaints</th>
            <th className="px-3 py-2">Notes</th>
          </tr>
        </thead>
        <tbody>
          {entries.map((e) => (
            <tr key={e.date} className="border-t border-slate-100 align-top dark:border-slate-800">
              <td className="whitespace-nowrap px-3 py-2 tabular-nums">{e.date}</td>
              <td className="px-2 py-2 text-right tabular-nums">{e.mood ?? "–"}</td>
              <td className="px-2 py-2 text-right tabular-nums">{e.energy ?? "–"}</td>
              <td className="px-2 py-2">
                <span className="flex flex-wrap gap-1">
                  {e.complaints.map((c) => (
                    <Badge key={c} tone="warn">
                      {c}
                    </Badge>
                  ))}
                </span>
              </td>
              <td className="px-3 py-2">
                {e.good && <p>+ {e.good}</p>}
                {e.bad && <p className="text-slate-500">− {e.bad}</p>}
                {e.notes && <p className="text-xs text-slate-500">{e.notes}</p>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}
