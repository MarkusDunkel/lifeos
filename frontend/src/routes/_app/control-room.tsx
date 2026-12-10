import { createFileRoute } from "@tanstack/react-router";
import { useCallback } from "react";
import { RoomPage } from "../../features/room/RoomPage";
import type { RoomSearch } from "../../features/room/RoomPage";

const text = (value: unknown) => (typeof value === "string" && value ? value : undefined);
const count = (value: unknown, least: number) => {
  const n = typeof value === "number" ? value : typeof value === "string" && value ? Number(value) : NaN;
  return Number.isInteger(n) && n >= least ? n : undefined;
};

/**
 * Everything that is open has an address: ``?block=start`` (a block), ``?contract=C1`` (the
 * list), ``&ticket=7`` (one contract), ``?process=applications-circle&run=7`` (a run of the circle, ``&step=`` a moment in it).
 */
export const Route = createFileRoute("/_app/control-room")({
  validateSearch: (search: Record<string, unknown>): RoomSearch => ({
    process: text(search.process),
    block: text(search.block),
    contract: text(search.contract),
    ticket: count(search.ticket, 1),
    run: count(search.run, 1),
    step: count(search.step, 0),
  }),
  component: ControlRoom,
});

function ControlRoom() {
  const search = Route.useSearch();
  const navigate = Route.useNavigate();
  const onSearch = useCallback((next: RoomSearch) => navigate({ search: next }), [navigate]);
  return <RoomPage search={search} onSearch={onSearch} />;
}
