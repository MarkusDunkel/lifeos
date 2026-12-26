"""Placing a new ticket on the board survives a single GitHub hiccup."""

from __future__ import annotations

from typing import Any

import pytest
from test_agents import FakeGitHub, vault  # noqa: F401  (fixture)

from lifeos.agents.config import load_config
from lifeos.agents.inbox import create_board_ticket
from lifeos.connectors.github.client import GitHubError


class Flaky(FakeGitHub):
    """Fails the first call of each named step once."""

    def __init__(self, fail: set[str]) -> None:
        super().__init__()
        self.fail = set(fail)
        self.created = 0

    def create_issue(self, repo_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        self.created += 1
        return super().create_issue(repo_id, changes)

    def add_to_project(self, project_id: str, content_id: str) -> str:
        if "add" in self.fail:
            self.fail.discard("add")
            raise GitHubError("Something went wrong while executing your query")
        return super().add_to_project(project_id, content_id)

    def set_field(self, project_id, item_id, f, value) -> None:
        if "set" in self.fail:
            self.fail.discard("set")
            raise GitHubError("Something went wrong while executing your query")
        super().set_field(project_id, item_id, f, value)


def _gh(fail: set[str]) -> Flaky:
    gh = Flaky(fail)
    gh.add_project(3, ["New", "Todo", "In Progress", "Review", "Done"])
    return gh


@pytest.mark.parametrize("fail", [{"add"}, {"set"}])
def test_one_hiccup_still_places_the_ticket(vault, fail) -> None:  # noqa: F811
    gh, waits = _gh(fail), []
    created = create_board_ticket(gh, load_config(vault), "someone/board", "T", "body",
                                  column="Review", sleep=waits.append)  # fmt: skip
    assert created is not None and gh.created == 1  # no second issue
    assert gh.values(created["itemId"])["Status"] == "Review"
    assert waits == [2.0]


def test_a_second_failure_is_raised(vault) -> None:  # noqa: F811
    gh = _gh(set())

    def always(self, project_id, content_id):
        raise GitHubError("down")

    gh.add_to_project = always.__get__(gh)  # type: ignore[method-assign]
    with pytest.raises(GitHubError):
        create_board_ticket(gh, load_config(vault), "someone/board", "T", "body",
                            sleep=lambda s: None)  # fmt: skip
