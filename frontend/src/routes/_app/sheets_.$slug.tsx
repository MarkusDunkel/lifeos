import { createFileRoute } from "@tanstack/react-router";
import { SheetPage } from "../../features/sheets/SheetsPage";

export const Route = createFileRoute("/_app/sheets_/$slug")({
  component: Sheet,
});

function Sheet() {
  const { slug } = Route.useParams();
  return <SheetPage slug={slug} />;
}
