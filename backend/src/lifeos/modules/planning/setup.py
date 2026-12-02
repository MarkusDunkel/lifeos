"""Build the planner the same way for the web app and the worker."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from lifeos.connectors.google.sync import CalendarSync
from lifeos.core.config import Settings
from lifeos.core.vault import Vault
from lifeos.modules.planning.planner import Planner


def build_planner(
    settings: Settings,
    vault: Vault,
    calendar: CalendarSync,
    study_overview: Callable[[], list[dict[str, Any]]] | None = None,
) -> Planner:
    if study_overview is None:
        from lifeos.modules.study.service import StudyService

        study_overview = StudyService(vault, settings.timezone).overview
    return Planner(
        vault,
        settings.timezone,
        calendar,
        study_overview,
        settings.planning_dir,
        university_tasks=university_tasks(settings, vault),
    )


def university_tasks(settings: Settings, vault: Vault) -> Callable[[], list[dict[str, Any]]] | None:
    """The open tickets of the University board, read when a planning run starts."""
    token = settings.github_token
    repo = next(iter(settings.github_repo_list), None)
    if not (token and repo and settings.university_project):
        return None
    from lifeos.connectors.github.client import GitHubClient
    from lifeos.modules.tasks.planner import UniPlanner

    board = UniPlanner(
        vault, lambda: GitHubClient(token), repo, settings.university_project, settings.timezone
    )
    return board.open_tasks
