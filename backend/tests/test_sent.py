"""The file store, project sheets, sent records and the download."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient
from PIL import Image
from pypdf import PdfReader, PdfWriter

from lifeos.core.files import FileStore, compress_scans
from lifeos.core.vault import Vault, VaultPathError
from lifeos.modules.applications.service import INDEX_FILE, Applications
from lifeos.modules.jobsearch.store import JobStore
from lifeos.modules.reviews.service import ReviewService
from lifeos.modules.sent.migrate import migrate
from lifeos.modules.sent.service import (
    CERTIFICATES,
    CERTIFICATES_ORIGINAL,
    MODES,
    SENT_FILE,
    SentError,
    SentService,
    contact_of,
    read_records,
    used_sheets,
)
from lifeos.modules.sheets.service import SHEETS_DIR, SheetError, Sheets, package_yaml

NAME = "2026-01-01 Beispiel AG – Tester"
APP = f"ready/knowledge/Career/Applications/Drafts/{NAME}"
SENT_APP = f"ready/knowledge/Career/Applications/Sent/{NAME}"  # where it lies once sent
SHEET = f"{SHEETS_DIR}/ai"


def pdf(pages: int = 1) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=200, height=200)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def scan(quality: int) -> bytes:
    """A PDF with one scanned page: a noisy picture, saved as a JPEG of this quality."""
    out = io.BytesIO()
    Image.effect_noise((400, 600), 20).convert("RGB").save(out, "PDF", quality=quality)
    return out.getvalue()


def pages(data: bytes) -> int:
    return len(PdfReader(io.BytesIO(data)).pages)


@pytest.fixture
def vault(vault_root: Path) -> Vault:
    folder = vault_root / APP
    folder.mkdir(parents=True)
    (folder / "Application.md").write_text(
        "---\ncompany: Beispiel AG\nposition: Tester\nticket: https://example.org/1\n---\n\n"
        "# Application\n\n## History\n\n- 2026-01-01: selected\n",
        encoding="utf-8",
    )
    (folder / "Posting.md").write_text(
        "---\ncompany: Beispiel AG\nposition: Tester\nplace: Graz\n"
        "source: https://example.org/job\n---\n\n# Tester\n",
        encoding="utf-8",
    )
    draft = {"language": "en", "letter": {
        "recipient": ["Beispiel AG", "z. Hd. Frau Kreuzer", "Graz"],
        "salutation": "Dear Ms Kreuzer,",
    }}  # fmt: skip
    (folder / "draft.json").write_text(json.dumps(draft), encoding="utf-8")
    for name in ("Anschreiben.md", "Lebenslauf.md"):
        (folder / name).write_text("# text\n", encoding="utf-8")
    package = {"title": "Beispiel AG", "documents": [
        {"label": "Anschreiben", "source": "Anschreiben.md",
         "view": {"type": "pdf-generated", "generator": "application-letter",
                  "input": "draft.json"}},
        {"label": "Lebenslauf", "source": "Lebenslauf.md",
         "view": {"type": "pdf-generated", "generator": "application-cv", "input": "draft.json"}},
    ]}  # fmt: skip
    (folder / "review.yaml").write_text(yaml.safe_dump(package), encoding="utf-8")
    sheet = vault_root / SHEET
    sheet.mkdir(parents=True)
    (sheet / "sheet.typ").write_text("= Sheet\n", encoding="utf-8")
    (sheet / "Sheet.md").write_text("# Sheet\n", encoding="utf-8")
    (sheet / "review.yaml").write_text(package_yaml("AI"), encoding="utf-8")
    (sheet / "sheet.yaml").write_text("title: AI\ndefault: true\nversions: []\n", encoding="utf-8")
    state = vault_root / ".lifeos" / "applications"
    state.mkdir(parents=True)
    index = {"1": {"folder": APP, "company": "Beispiel AG", "title": "Tester"}}
    (vault_root / INDEX_FILE).write_text(json.dumps(index), encoding="utf-8")
    cv = vault_root / "ready/knowledge/Career/Applications/Master"
    cv.mkdir(parents=True)
    (cv / "personal.yaml").write_text("name: Erika Muster\n", encoding="utf-8")
    return Vault.open(vault_root)


@pytest.fixture
def files(tmp_path: Path) -> FileStore:
    return FileStore.open(tmp_path / "files")


@pytest.fixture
def sheets(vault: Vault, files: FileStore) -> Sheets:
    return Sheets(vault, files, render=lambda source: pdf(1))


@pytest.fixture
def apps(vault: Vault, files: FileStore, sheets: Sheets, monkeypatch) -> Applications:
    generators = {"application-letter": lambda v, p: pdf(1), "application-cv": lambda v, p: pdf(2)}
    monkeypatch.setattr("lifeos.modules.reviews.service.default_generators", lambda: generators)
    return Applications(vault, JobStore(vault), None, None, None, files=files, sheets=sheets)


def send(apps: Applications) -> str | None:
    return apps.sent(SimpleNamespace(number=1))


# -- file store --------------------------------------------------------------------------


def test_file_store_keeps_paths_inside(files: FileStore) -> None:
    assert files.resolve("certificates/a.pdf").parent.name == "certificates"
    for bad in ("../x.pdf", "/etc/passwd", "a/../../x"):
        with pytest.raises(VaultPathError):
            files.resolve(bad)


def test_freeze_into_the_file_store_leaves_no_pdf_in_the_vault(
    vault: Vault, files: FileStore
) -> None:
    reviews = ReviewService(
        vault, files=files, generators={"application-letter": lambda v, p: pdf(),
                                        "application-cv": lambda v, p: pdf(2)}
    )  # fmt: skip
    written = reviews.freeze(APP, "2026-01-02", into="applications/x")
    assert written == [f"{APP}/review.yaml"]
    assert not list(vault.root.rglob("*.pdf"))
    assert files.resolve("applications/x/Anschreiben.pdf").is_file()
    assert pages(reviews.view(APP, 1)) == 2  # read back from the store


# -- project sheets ----------------------------------------------------------------------


def test_publish_stores_a_version_once(sheets: Sheets, files: FileStore, vault: Vault) -> None:
    sheet = sheets.publish("ai", "first")
    assert sheet["latest"] == 1 and not sheet["changed"]
    assert files.resolve("project-sheets/ai/v1.pdf").is_file()
    assert vault.resolve(f"{SHEET}/versions/v1.typ").is_file()
    with pytest.raises(SheetError) as err:
        sheets.publish("ai")
    assert err.value.status == 409
    vault.resolve(f"{SHEET}/sheet.typ").write_text("= Sheet 2\n", encoding="utf-8")
    assert sheets.get("ai")["changed"]
    assert sheets.ensure_version("ai")[0] == 2
    assert sheets.ensure_version("ai") == (2, [])


def test_fork_starts_a_new_sheet_without_versions(sheets: Sheets, vault: Vault) -> None:
    sheets.publish("ai")
    fork = sheets.fork("ai", "Data Governance")
    assert fork["slug"] == "data-governance" and fork["versions"] == []
    assert fork["forked_from"] == {"slug": "ai", "version": 1}
    assert vault.resolve(f"{SHEETS_DIR}/data-governance/sheet.typ").read_text() == "= Sheet\n"
    with pytest.raises(SheetError):
        sheets.fork("ai", "Data Governance")
    assert sheets.default() == "ai"
    sheets.set_default("data-governance")
    assert sheets.default() == "data-governance" and not sheets.get("ai")["default"]


def test_sheet_names_cannot_leave_the_folder(sheets: Sheets) -> None:
    with pytest.raises(SheetError):
        sheets.get("../CV")


# -- sending -----------------------------------------------------------------------------


def test_sent_records_what_went_out(apps: Applications, vault: Vault, files: FileStore) -> None:
    files.resolve(CERTIFICATES).parent.mkdir(parents=True)
    files.resolve(CERTIFICATES).write_bytes(pdf(3))
    assert send(apps) == "frozen: Anschreiben.pdf, Lebenslauf.pdf"
    assert not list(vault.root.rglob("*.pdf"))  # the vault stays text only
    record = yaml.safe_load(vault.resolve(f"{SENT_APP}/{SENT_FILE}").read_text(encoding="utf-8"))
    assert record["company"] == "Beispiel AG" and record["place"] == "Graz"
    assert record["contact"] == "Frau Kreuzer" and record["salutation"] == "Dear Ms Kreuzer"
    docs = record["documents"]
    assert docs["sheet"] == {"slug": "ai", "version": 1, "file": "project-sheets/ai/v1.pdf"}
    assert files.resolve(docs["letter"]).is_file() and files.resolve(docs["cv"]).is_file()
    assert files.resolve(docs["certificates"]["file"]).is_file()
    assert send(apps) == "already frozen"
    assert used_sheets(vault)[("ai", 1)][0]["company"] == "Beispiel AG"
    with pytest.raises(Exception, match="fixed"):
        apps.set_project_sheet(SENT_APP, "none")


def test_sent_without_sheet_and_certificates(apps: Applications, vault: Vault) -> None:
    assert apps.set_project_sheet(APP, "none")["sheet"] == "none"
    result = send(apps)
    assert "no project sheet" in result and "no certificates stored" in result
    record = yaml.safe_load(vault.resolve(f"{SENT_APP}/{SENT_FILE}").read_text(encoding="utf-8"))
    assert set(record["documents"]) == {"letter", "cv"}
    service = SentService(vault, apps.files)  # type: ignore[arg-type]
    assert names_and_pages(service.download(SENT_APP, "cv_application")[1]) == {
        f"{NAME}/Erika Muster – CV.pdf": 2,
        f"{NAME}/Erika Muster – Application.pdf": 1,  # what is missing is left out
    }


def test_sent_moves_the_application_to_sent_and_tells_who_listens(
    apps: Applications, vault: Vault
) -> None:
    moves: list[tuple[int, str]] = []
    apps.on_moved = lambda number, folder: moves.append((number, folder))
    send(apps)
    assert moves == [(1, SENT_APP)] and apps.index()["1"]["folder"] == SENT_APP
    assert not vault.resolve(APP).exists()
    assert vault.resolve(f"{SENT_APP}/{SENT_FILE}").is_file()
    assert [r["folder"] for r in SentService(vault, apps.files).list()["items"]] == [SENT_APP]  # type: ignore[arg-type]
    assert send(apps) == "already frozen"
    assert moves == [(1, SENT_APP)]  # it lies in Sent/ already


def test_a_sent_folder_of_the_same_name_is_never_overwritten(
    apps: Applications, vault: Vault
) -> None:
    taken = vault.resolve(SENT_APP)
    taken.mkdir(parents=True)
    (taken / "Anschreiben.md").write_text("an earlier application\n", encoding="utf-8")

    def broken(number: int, folder: str) -> None:
        raise RuntimeError("the room is not reachable")

    apps.on_moved = broken  # the move counts even when nobody could be told
    assert send(apps) == "frozen: Anschreiben.pdf, Lebenslauf.pdf; no certificates stored"
    assert apps.index()["1"]["folder"] == f"{SENT_APP} (2)"
    assert vault.resolve(f"{SENT_APP} (2)/{SENT_FILE}").is_file()
    assert (taken / "Anschreiben.md").read_text(encoding="utf-8") == "an earlier application\n"


def test_sent_records_are_found_in_the_stage_folders_and_in_the_layout_before(
    vault: Vault,
) -> None:
    record = "sent: 2026-01-0{n}\ncompany: Firma {n}\ndocuments: {{}}\n"
    old = "ready/knowledge/Career/Applications/2026-01-01 Firma 1 – Dev"  # not moved yet
    deep = f"{SENT_APP}/copy"  # deeper than an application: not a record
    for n, folder in enumerate((old, SENT_APP, deep), start=1):
        vault.resolve(folder).mkdir(parents=True)
        vault.resolve(f"{folder}/{SENT_FILE}").write_text(record.format(n=n), encoding="utf-8")
    assert sorted(r["company"] for r in read_records(vault)) == ["Firma 1", "Firma 2"]


def test_contact_of() -> None:
    assert contact_of(["X GmbH", "Attn: Jane Doe"]) == "Jane Doe"
    assert contact_of(["X GmbH", "Graz"]) == ""


# -- the download ------------------------------------------------------------------------


def names_and_pages(data: bytes) -> dict[str, int]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: pages(archive.read(name)) for name in archive.namelist()}


def test_download_modes(apps: Applications, vault: Vault, files: FileStore) -> None:
    service = SentService(vault, files)
    service.set_certificates(pdf(3))
    send(apps)
    folder = NAME
    name, data = service.download(SENT_APP, "bundle")
    assert name == f"{folder}.zip"
    assert names_and_pages(data) == {
        f"{folder}/Erika Muster – Application.pdf": 4,  # letter 1 + CV 2 + sheet 1
        f"{folder}/Erika Muster – Certificates.pdf": 3,
    }
    assert names_and_pages(service.download(SENT_APP, "bundle_cv")[1]) == {
        f"{folder}/Erika Muster – Application.pdf": 2,  # letter 1 + sheet 1
        f"{folder}/Erika Muster – CV.pdf": 2,
        f"{folder}/Erika Muster – Certificates.pdf": 3,
    }
    assert names_and_pages(service.download(SENT_APP, "cv_application")[1]) == {
        f"{folder}/Erika Muster – CV.pdf": 2,
        f"{folder}/Erika Muster – Application.pdf": 5,  # letter 1 + sheet 1 + certificates 3
    }
    assert MODES["cv_application"][1][1] == ("letter", "sheet", "certificates")  # in this order
    assert names_and_pages(service.download(SENT_APP, "single")[1]) == {
        f"{folder}/Erika Muster – Application.pdf": 7
    }
    assert names_and_pages(service.download(SENT_APP, "separate")[1]) == {
        f"{folder}/Erika Muster – Cover Letter.pdf": 1,
        f"{folder}/Erika Muster – CV.pdf": 2,
        f"{folder}/Erika Muster – Project Sheet.pdf": 1,
        f"{folder}/Erika Muster – Certificates.pdf": 3,
    }
    with pytest.raises(SentError):
        service.download(SENT_APP, "other")
    # the mode belongs to the application: remembered in sent.yaml, used by its download
    assert service.list()["items"][0]["mode"] == "bundle"
    assert len(names_and_pages(service.download(SENT_APP)[1])) == 2
    assert service.set_mode(SENT_APP, "separate") == {"folder": SENT_APP, "mode": "separate"}
    assert service.list()["items"][0]["mode"] == "separate"
    assert len(names_and_pages(service.download(SENT_APP)[1])) == 4
    with pytest.raises(SentError):
        service.set_mode(SENT_APP, "other")
    # later certificates do not change what went out
    service.set_certificates(pdf(5))
    assert names_and_pages(service.download(SENT_APP, "single")[1]) == {
        f"{folder}/Erika Muster – Application.pdf": 7
    }


def test_download_uses_todays_certificates_when_none_were_kept(
    apps: Applications, vault: Vault, files: FileStore
) -> None:
    send(apps)
    service = SentService(vault, files)
    assert not service.list()["items"][0]["certificates_current"]
    service.set_certificates(pdf(2))
    item = service.list()["items"][0]
    assert item["certificates_current"] and "certificates" in item["parts"]
    with pytest.raises(SentError) as err:
        service.set_certificates(b"not a pdf")
    assert err.value.status == 422


# -- migration ---------------------------------------------------------------------------


def test_migration_moves_pdfs_out_of_the_vault(
    vault: Vault, files: FileStore, sheets: Sheets, apps: Applications
) -> None:
    ReviewService(vault, generators={
        "application-letter": lambda v, p: pdf(), "application-cv": lambda v, p: pdf(2),
    }).freeze(APP, "2026-01-03")  # the old way: PDFs beside the sources  # fmt: skip
    old = vault.root / "ready/knowledge/Career/Project-Page"
    old.mkdir()
    (old / "page.typ").write_text("= Old\n", encoding="utf-8")
    (old / "Page.md").write_text("# Old\n", encoding="utf-8")
    (old / "Page.pdf").write_bytes(pdf())
    assert len(list(vault.root.rglob("*.pdf"))) == 3

    paths = migrate(vault, files, apps, sheets, "first", "First sheet")
    assert not list(vault.root.rglob("*.pdf")) and not old.exists()
    assert APP in paths and f"{SHEETS_DIR}/first" in paths
    assert sheets.get("first")["latest"] == 1
    record = yaml.safe_load(vault.resolve(f"{APP}/{SENT_FILE}").read_text(encoding="utf-8"))
    assert record["sent"] == "2026-01-03"
    assert files.resolve(record["documents"]["cv"]).is_file()
    assert migrate(vault, files, apps, sheets, "first", "First sheet") == [SHEETS_DIR]


# -- certificates ------------------------------------------------------------------------


def test_scans_are_stored_smaller_at_full_resolution(vault: Vault, files: FileStore) -> None:
    original = scan(98)
    info = SentService(vault, files).set_certificates(original)
    stored = files.resolve(CERTIFICATES).read_bytes()
    assert info["bytes"] == len(stored) < len(original) * 0.8 and info["pages"] == 1
    assert PdfReader(io.BytesIO(stored)).pages[0].images[0].image.size == (400, 600)
    assert files.resolve(CERTIFICATES_ORIGINAL).read_bytes() == original
    assert compress_scans(stored) == stored  # a second round changes nothing


def test_other_pdfs_are_stored_as_they_are() -> None:
    for data in (pdf(2), scan(60), b"%PDF broken"):
        assert compress_scans(data) == data


# -- API ---------------------------------------------------------------------------------


def test_api(client: TestClient, vault: Vault, settings) -> None:
    assert client.get("/api/sheets").json()[0]["slug"] == "ai"
    assert client.get("/api/sent").json() == {
        "items": [], "certificates": {"present": False},
        "modes": ["bundle", "bundle_cv", "cv_application", "single", "separate"],
    }  # fmt: skip
    bad = client.put("/api/sent/certificates", content=b"hello")
    assert bad.status_code == 422
    ok = client.put("/api/sent/certificates", content=pdf(2))
    assert ok.json()["pages"] == 2
    assert client.get("/api/sent/certificates").headers["content-type"] == "application/pdf"
    assert not list(vault.root.rglob("*.pdf"))
    sheet = client.get("/api/applications/sheet", params={"folder": APP}).json()
    assert sheet["sheet"] == "ai" and sheet["options"] == ["ai", "none"]
    changed = client.put("/api/applications/sheet", params={"folder": APP}, json={"sheet": "none"})
    assert changed.json()["sheet"] == "none"
    assert client.get("/api/sent/download", params={"folder": APP}).status_code == 404
    assert client.get("/api/applications/sheet", params={"folder": "ready"}).status_code == 404
