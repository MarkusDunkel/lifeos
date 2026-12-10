"""Control room v2 API: the pipeline, its contracts and the repairs."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from lifeos.modules.room.service import Room


class RepairRequest(BaseModel):
    action: str = Field(min_length=1, max_length=40)
    ticket: int = Field(ge=1)
    run: int | None = Field(default=None, ge=1)
    agent: str = Field(default="", max_length=40)
    by: str = Field(default="owner", max_length=60)  # who asks: the owner, or an agent's name


def build_router(room: Room) -> APIRouter:
    router = APIRouter(prefix="/api/room", tags=["room"])

    @router.get("/definitions")
    def definitions() -> dict[str, Any]:
        """What the room knows: blocks, contracts and vocabulary as the vault defines them."""
        return room.definitions.to_json()

    @router.get("/pipeline")
    def pipeline() -> dict[str, Any]:
        return room.pipeline()

    @router.get("/contracts/{contract}")
    def listing(contract: str) -> dict[str, Any]:
        return {"contract": contract, "items": room.listing(contract)}

    @router.get("/contracts/{contract}/{ticket}")
    def contract(contract: str, ticket: int, run: int | None = Query(default=None, ge=1),
                 step: int | None = Query(default=None, ge=0)) -> dict[str, Any]:  # fmt: skip
        return room.contract(contract, ticket, run, step)

    @router.get("/runs")
    def runs(ticket: int | None = Query(default=None, ge=1)) -> dict[str, Any]:
        return {"items": room.runs(ticket)}

    @router.get("/runs/{number}")
    def run(number: int, step: int | None = Query(default=None, ge=0)) -> dict[str, Any]:
        return room.run_view(number, step)

    @router.get("/reds")
    def reds() -> dict[str, Any]:
        return {"items": room.reds()}

    @router.post("/repair")
    def repair(body: RepairRequest) -> dict[str, Any]:
        return room.repair(body.action, body.ticket, run=body.run, agent=body.agent,
                           requested_by=body.by)  # fmt: skip

    return router
