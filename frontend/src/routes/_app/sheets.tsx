import { createFileRoute } from "@tanstack/react-router";
import { SheetsPage } from "../../features/sheets/SheetsPage";

export const Route = createFileRoute("/_app/sheets")({
  component: SheetsPage,
});
