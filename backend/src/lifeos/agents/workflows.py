"""Workflows that agents with ``runner: workflow`` run, by the name in their definition.

A workflow gets a :class:`~lifeos.agents.team.RunContext`, returns a
:class:`~lifeos.agents.team.RunResult` and raises
:class:`~lifeos.agents.team.AgentBlocked` when it needs an answer from the owner. It only
returns content; board writes, the run log and the commit are done by the team.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from lifeos.agents.billing import Plan
from lifeos.agents.config import AgentDef
from lifeos.agents.llm import Llm, LlmSettings, default_llm
from lifeos.agents.releases import AppRepo, DeployQueue
from lifeos.agents.team import Workflow

if TYPE_CHECKING:
    from lifeos.core.config import Settings


def llm_settings(settings: Settings) -> LlmSettings:
    return LlmSettings(
        eur_per_usd=settings.agents_eur_per_usd,
        claude_command=settings.claude_command,
        claude_timeout=settings.claude_timeout,
        public_url=settings.public_url,
    )


def billing_plan(settings: Settings) -> Plan:
    """The plan's API credits, for :func:`lifeos.agents.billing.configure`."""
    return Plan(
        budget_usd=settings.api_credit_usd,
        refresh_day=settings.api_credit_day,
        relief_at=settings.api_relief_at,
    )


def build_llm_factory(settings: Settings) -> Callable[[AgentDef], Llm]:
    """Model access per agent, as its ``billing:`` asks (used by the assistant)."""
    model_settings = llm_settings(settings)
    return lambda agent: default_llm(agent, model_settings)


def build_release(settings: Settings) -> tuple[DeployQueue | None, AppRepo | None]:
    """The deploy queue and app repository for releasing pull requests (both None when
    LIFEOS_APP_REPO is not set)."""
    if not settings.app_repo or not settings.github_token:
        return None, None
    queue = DeployQueue(settings.state_dir / "deploy") if settings.state_dir else None
    return queue, AppRepo(settings.app_repo, settings.deploy_branch, settings.github_token)


def build_workflows(settings: Settings) -> dict[str, Workflow]:
    from lifeos.agents.assistant_work import make_assistant_workflow
    from lifeos.modules.applications import writer
    from lifeos.modules.career.designer import make_profile_designer

    model_settings = llm_settings(settings)
    return {
        "application-writer": _application_workflow(settings, model_settings)
        or writer.make_application_writer(model_settings),
        "profile-designer": make_profile_designer(model_settings),
        "assistant": make_assistant_workflow(
            model_settings, app_repo=settings.app_repo, deploy_branch=settings.deploy_branch
        ),
    }


def _application_workflow(settings: Settings, model_settings: LlmSettings) -> Workflow | None:
    """The application circle when it is switched on (``LIFEOS_APPLICATION_CIRCLE``): tickets
    in Active go to its four agents and their manager instead of the application writer."""
    if not settings.application_circle:
        return None
    from lifeos.core.db import Database
    from lifeos.core.files import FileStore
    from lifeos.core.vault import Vault
    from lifeos.modules.applications.circle import make_application_circle
    from lifeos.modules.room.definitions import Definitions
    from lifeos.modules.room.service import Room
    from lifeos.modules.room.store import RoomStore

    vault = Vault.open(settings.vault_root)
    room = Room(RoomStore(Database.for_vault(vault)), circle_enabled=True,
                definitions=Definitions(vault))  # fmt: skip
    return make_application_circle(model_settings, room, FileStore.open(settings.files_dir))
