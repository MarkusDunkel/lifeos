import { createFileRoute } from "@tanstack/react-router";
import { SendPage } from "../../features/send/SendPage";

export const Route = createFileRoute("/_app/sent")({
  component: SendPage,
});
