"""API for the agents page: list the AI teammates and switch how they are paid."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from lifeos.agents.admin import AgentAdmin, AgentAdminError


class BillingChange(BaseModel):
    billing: str
    revision: str | None = None  # revision of the agent file the change is based on


Billing = Literal["api", "subscription"]


class _Filled(BaseModel):
    """A response whose fields are always in the answer (null or the default when the
    service left one out), so the contract names every field as present."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class AgentProcessOut(BaseModel):
    """A process that calls the agent, with its schedule in plain words."""

    id: str
    ref: str
    label: str
    trigger: str
    enabled: bool


class LastJobOut(BaseModel):
    """The newest run of the worker job the agent works in: often only a check for work."""

    at: str
    status: str | None
    message: str


class AgentQuotaOut(_Filled):
    """An agent's processes, runs and tokens today, and its limits."""

    processes: list[AgentProcessOut]
    runsToday: int
    dailyLimit: int | None
    exhausted: bool
    tokensToday: int = 0  # all its model calls today (local day)
    usdToday: float = 0.0  # what the API billed for them
    tokens7d: list[int] = []  # per local day, the last seven days, today last
    lastCall: str | None = None  # its last model call (from the token ledger)
    lastJob: LastJobOut | None = None
    lastLog: str | None = None  # newest entry of its run log: time · ticket · outcome
    note: str = ""
    limits: list[str] = []


class AgentSummaryOut(BaseModel):
    name: str
    title: str
    board: str | None
    boardTitle: str | None
    model: str
    billing: Billing
    runner: str  # "workflow": a teammate on a board; anything else runs inside a process
    path: str
    revision: str | None
    quota: AgentQuotaOut | None  # null when the counters could not be read


class AgentsOverviewOut(BaseModel):
    agents: list[AgentSummaryOut]
    billingOptions: list[Billing]
    errors: list[str]


def build_router(admin: AgentAdmin) -> APIRouter:
    router = APIRouter(prefix="/api/agents", tags=["agents"])

    @router.get("")
    def overview() -> AgentsOverviewOut:
        return AgentsOverviewOut.model_validate(admin.overview())

    @router.put("/{name}/billing")
    def set_billing(name: str, change: BillingChange) -> AgentSummaryOut:
        try:
            summary = admin.set_billing(name, change.billing, change.revision)
            return AgentSummaryOut.model_validate(summary)
        except AgentAdminError as exc:
            raise HTTPException(exc.status, str(exc)) from exc

    return router
