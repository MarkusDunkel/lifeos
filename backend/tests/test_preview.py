"""Previews: the app starts from the synthetic seed vault with a clean env."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from lifeos.core.config import Settings
from lifeos.main import create_app

SEED = Path(__file__).resolve().parents[2] / "seed" / "vault"


@pytest.fixture
def preview(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """What a preview sets: the vault, login off, FACTORY_PREVIEW – nothing else."""
    vault = tmp_path / "seed-vault"
    shutil.copytree(SEED, vault)
    monkeypatch.setenv("LIFEOS_VAULT_ROOT", str(vault))
    monkeypatch.setenv("LIFEOS_AUTH_DISABLED", "true")
    monkeypatch.setenv("FACTORY_PREVIEW", "1")
    return TestClient(create_app(Settings()))  # type: ignore[call-arg]  # read from the env


def test_without_secret_only_when_login_is_off(tmp_path: Path) -> None:
    settings = Settings(vault_root=tmp_path, auth_disabled=True)
    assert len(settings.session_secret) >= 32
    with pytest.raises(ValidationError, match="LIFEOS_SESSION_SECRET"):
        Settings(vault_root=tmp_path)
    with pytest.raises(ValidationError, match="LIFEOS_SESSION_SECRET"):
        Settings(vault_root=tmp_path, session_secret="short")


def test_health_tells_the_preview(preview: TestClient) -> None:
    assert preview.get("/api/health").json()["preview"] is True


def test_health_outside_a_preview(settings: Settings) -> None:
    assert TestClient(create_app(settings)).get("/api/health").json()["preview"] is False


def test_seed_vault_fills_the_pages(preview: TestClient) -> None:
    tree = str(preview.get("/api/knowledge/tree").json())
    for page in ("Willkommen.md", "Hochbeet.md", "Sternwarte.md", "Rezepte.md"):
        assert page in tree
    subjects = preview.get("/api/study/subjects").json()
    assert "Astronomie für Einsteiger" in str(subjects)
    assert len(preview.get("/api/notes").json()["notes"]) == 5
    assert preview.get("/api/workspaces").status_code == 200
    assert "helper" in str(preview.get("/api/agents").json())


def test_outside_services_report_not_connected(preview: TestClient) -> None:
    calendar = preview.get("/api/calendar/status").json()
    assert calendar["configured"] is False and calendar["connected"] is False
    for path in ("/api/moodle/status", "/api/control/status", "/api/planning/status"):
        assert preview.get(path).status_code == 200, path
