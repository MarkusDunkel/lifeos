import { createFileRoute } from "@tanstack/react-router";
import { type JobsView, JobsPage } from "../../features/jobsearch/JobsPage";

export const Route = createFileRoute("/_app/jobs")({
  validateSearch: (search: Record<string, unknown>): { view?: JobsView } => ({
    view:
      search.view === "dashboard" || search.view === "catalogue" || search.view === "map" || search.view === "ams"
        ? search.view
        : undefined,
  }),
  component: Jobs,
});

function Jobs() {
  const { view } = Route.useSearch();
  const navigate = Route.useNavigate();
  return (
    <JobsPage
      view={view ?? "recommendations"}
      onView={(v) => navigate({ search: { view: v === "recommendations" ? undefined : v } })}
    />
  );
}
