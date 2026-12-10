"""Load personal data and the master CV from the vault."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import ValidationError

from lifeos.core.extract.text import front_matter
from lifeos.core.vault import KNOWLEDGE, Vault
from lifeos.modules.applications.model import MasterCv, Personal

CAREER = f"{KNOWLEDGE}/Career"
# Everything about applications lies in one folder: the knowledge, the master CV and one
# folder per application, sorted by where it stands (``START.md`` there explains the layout).
APPLICATIONS_DIR = f"{CAREER}/Applications"
START_FILE = f"{APPLICATIONS_DIR}/START.md"  # the entry page: what lies where
KNOWLEDGE_DIR = f"{APPLICATIONS_DIR}/Knowledge"  # what a good application is; lessons learned
LESSONS_FILE = f"{KNOWLEDGE_DIR}/Lessons.md"
ABOUT_FILE = f"{KNOWLEDGE_DIR}/Applicant.md"
CV_DIR = f"{APPLICATIONS_DIR}/Master"
PERSONAL_FILE = f"{CV_DIR}/personal.yaml"
MASTER_FILE = f"{CV_DIR}/cv.yaml"
DRAFTS_DIR = f"{APPLICATIONS_DIR}/Drafts"  # applications in work
SENT_DIR = f"{APPLICATIONS_DIR}/Sent"  # sent applications, frozen: the models for new ones
ARCHIVE_DIR = f"{APPLICATIONS_DIR}/Archive"  # abandoned, never a model
STAGES = (DRAFTS_DIR, SENT_DIR, ARCHIVE_DIR)
# the layout until 2026-12-10, for the migrations: copies of sent letters and CVs, the guide,
# the master CV next to the applications
OLD_EXAMPLES_DIR = f"{APPLICATIONS_DIR}/Examples"
OLD_EXAMPLE_CVS_DIR = f"{OLD_EXAMPLES_DIR}/CV"
OLD_GUIDE_FILE = f"{CAREER}/Application-Guide.md"
OLD_CV_DIR = f"{CAREER}/CV"
# who the owner is and how he wants to be positioned: what the matcher and the profile
# designer read of the application knowledge
GUIDE_FILE = ABOUT_FILE
# in an application folder
FIRST_DRAFT_LETTER = "first-draft-letter.md"  # the writer's first draft, never overwritten
FIRST_DRAFT_CV = "first-draft-cv.md"
COMMENTS_FILE = "Comments.md"  # every review comment of the owner on this application
LEARNED_FILE = "Learned.md"  # in a sent application: what the learning agent took from it


def is_application_folder(folder: str) -> bool:
    """``folder`` names an application: one level below Drafts, Sent or Archive."""
    folder = folder.strip("/")
    return any(
        folder.startswith(f"{stage}/") and "/" not in folder[len(stage) + 1 :] for stage in STAGES
    )


class ProfileError(Exception):
    pass


@dataclass
class Profile:
    personal: Personal
    master: MasterCv
    photo: Path | None


def _yaml(vault: Vault, rel: str) -> dict:
    path = vault.resolve(rel)
    if not path.is_file():
        raise ProfileError(f"missing {rel} in the vault")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ProfileError(f"{rel} is not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ProfileError(f"{rel} must contain a mapping")
    return data


def load_personal(vault: Vault) -> Personal:
    try:
        return Personal.model_validate(_yaml(vault, PERSONAL_FILE))
    except ValidationError as exc:
        raise ProfileError(f"invalid personal data: {exc}") from exc


def application_address(vault: Vault, folder: str) -> str | None:
    """The key of the sender address an application folder names (``address:`` in its
    ``Application.md``); None when it names none."""
    try:
        text = vault.resolve(f"{folder}/Application.md").read_text(encoding="utf-8")
    except OSError:
        return None
    return str(front_matter(text).get("address") or "").strip() or None


def load_profile(vault: Vault, address: str | None = None) -> Profile:
    """Personal data and master CV; ``address``: key of the sender address (the default one
    when it is none or unknown)."""
    try:
        personal = Personal.model_validate(_yaml(vault, PERSONAL_FILE)).at(address)
        master = MasterCv.model_validate(_yaml(vault, MASTER_FILE))
    except ValidationError as exc:
        raise ProfileError(f"invalid CV data: {exc}") from exc
    ids = [p.id for p in master.positions] + [e.id for e in master.education]
    bullets = [b.id for p in master.positions for b in p.bullets] + [
        b.id for e in master.education for b in e.bullets
    ]
    for kind, values in (("entry", ids), ("bullet", bullets)):
        dupes = {v for v in values if values.count(v) > 1}
        if dupes:
            raise ProfileError(f"duplicate {kind} ids in the master CV: {', '.join(sorted(dupes))}")
    photo = None
    if personal.photo:
        photo = vault.resolve(f"{CV_DIR}/{personal.photo}")
        if not photo.is_file():
            raise ProfileError(f"photo {personal.photo} not found in {CV_DIR}")
    return Profile(personal, master, photo)
