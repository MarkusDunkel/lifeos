"""WhatsApp import: listener events and chat exports → notes, media read once."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from lifeos.connectors.whatsapp.sync import (
    MEDIA,
    STORE,
    Busy,
    WhatsAppImport,
    normal,
    parse_export,
)
from lifeos.core.extract.media import ImageReading, MediaReader, Unavailable, kind_of
from lifeos.core.files import FileStore
from lifeos.core.vault import Vault

KB = "ready/knowledge/WhatsApp"
GROUP = "123456@g.us"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
TZ = "Europe/Vienna"


class FakeLooker:
    def __init__(self) -> None:
        self.images = 0
        self.pdfs = 0

    def image(self, data: bytes) -> ImageReading:
        self.images += 1
        return ImageReading(kind="board", text="E = mc^2", description="A formula on a board.")

    def pdf(self, data: bytes) -> str:
        self.pdfs += 1
        return "## Page 1\n\nscanned text"


class Setup:
    def __init__(self, tmp_path: Path, vault_root: Path) -> None:
        self.vault_root = vault_root
        self.files = FileStore.open(tmp_path / "files")
        self.events = tmp_path / "state" / "whatsapp" / "events"
        self.events.mkdir(parents=True)
        self.looker = FakeLooker()
        self.heard: list[str] = []

        def transcribe(path: Path) -> str:
            self.heard.append(path.name)
            return "Treffen wir uns um drei?"

        self.reader = MediaReader(self.looker, transcribe)

    def importer(self, reader: MediaReader | None = None, **kw) -> WhatsAppImport:
        return WhatsAppImport(
            Vault.open(self.vault_root),
            self.files,
            self.events,
            reader or self.reader,
            timezone=TZ,
            public_url="https://lifeos.example",
            clock=lambda: datetime(2026, 3, 10, 12, 0, tzinfo=UTC),
            **kw,
        )

    def emit(self, *events: dict, name: str = "2026-03.jsonl") -> None:
        with (self.events / name).open("a", encoding="utf-8") as handle:
            for event in events:
                handle.write(json.dumps({"v": 1, "chat": GROUP, **event}) + "\n")

    def store_file(self, rel: str, data: bytes) -> None:
        path = self.files.resolve(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def note(self, month: str = "2026-03", group: str = "Study group") -> str:
        return (self.vault_root / KB / group / f"{month}.md").read_text(encoding="utf-8")


@pytest.fixture
def wa(tmp_path: Path, vault_root: Path) -> Setup:
    return Setup(tmp_path, vault_root)


def message(mid: str, time: str, text: str = "", **extra) -> dict:
    return {
        "op": "message", "id": mid, "chat_name": "Study group", "sender": "111@s.whatsapp.net",
        "sender_name": "Alex", "time": time, "kind": "text", "text": text, "source": "live",
        **extra,
    }  # fmt: skip


def picture(mid: str, time: str, name: str = "P1.png", sha: str = "aa", **extra) -> dict:
    return message(
        mid, time, kind="image", mime="image/png",
        file=f"whatsapp/123456/2026-03/{name}", sha256=sha, **extra,
    )  # fmt: skip


def test_events_become_one_note_per_group_and_month(wa: Setup) -> None:
    wa.emit(
        message("A1", "2026-03-01T09:00:00Z", "Exam is on Friday"),
        message("A2", "2026-03-01T09:05:00Z", "Which room?", sender_name="Sam", quoted_id="A1"),
        message("B1", "2026-04-02T08:00:00Z", "New month"),
    )
    report = wa.importer().run()
    assert report.messages == 3 and len(report.created) == 2
    note = wa.note()
    assert "type: whatsapp-messages" in note and "mirror: true" in note
    assert "**10:00 · Alex**" in note  # local time
    assert "*Antwort auf Alex: „Exam is on Friday“*" in note
    assert "New month" in wa.note("2026-04")
    # a second run reads nothing twice
    again = wa.importer().run()
    assert again.events == 0 and not again.changed


def test_a_half_written_line_waits_for_the_next_run(wa: Setup) -> None:
    wa.emit(message("A1", "2026-03-01T09:00:00Z", "one"))
    path = wa.events / "2026-03.jsonl"
    half = json.dumps({"v": 1, "chat": GROUP, **message("A2", "2026-03-01T09:01:00Z", "two")})
    with path.open("a", encoding="utf-8") as handle:
        handle.write(half[:40])
    assert wa.importer().run().messages == 1
    with path.open("a", encoding="utf-8") as handle:
        handle.write(half[40:] + "\n")
    assert wa.importer().run().messages == 1
    assert "two" in wa.note()


def test_media_are_read_once_and_written_into_the_note(wa: Setup) -> None:
    wa.store_file("whatsapp/123456/2026-03/P1.png", PNG)
    wa.store_file("whatsapp/123456/2026-03/V1.ogg", b"OggS-voice")
    wa.emit(
        picture("P1", "2026-03-01T09:00:00Z", text="from the lecture"),
        picture("P2", "2026-03-01T09:01:00Z"),  # the same file forwarded again
        message("V1", "2026-03-01T09:02:00Z", kind="audio", mime="audio/ogg; codecs=opus",
                ptt=True, seconds=75, file="whatsapp/123456/2026-03/V1.ogg", sha256="bb"),
    )  # fmt: skip
    report = wa.importer().run()
    assert report.media_read == 2 and report.media_waiting == 0
    assert wa.looker.images == 1 and wa.heard == ["V1.ogg"]
    note = wa.note()
    link = "[Bild](https://lifeos.example/api/whatsapp/file/123456/2026-03/P1.png) · Tafelbild"
    assert link in note
    assert "> *A formula on a board.*" in note and "> E = mc^2" in note
    assert "[Sprachnachricht (1:15)]" in note and "> Treffen wir uns um drei?" in note
    assert "from the lecture" in note
    wa.importer().run()
    assert wa.looker.images == 1  # the reading is kept
    media = json.loads((wa.vault_root / MEDIA).read_text(encoding="utf-8"))
    assert media["aa"]["label"] == "board"


def test_unavailable_tools_leave_files_waiting(wa: Setup) -> None:
    wa.store_file("whatsapp/123456/2026-03/P1.png", PNG)
    wa.store_file("whatsapp/123456/2026-03/V1.ogg", b"OggS")
    wa.emit(
        picture("P1", "2026-03-01T09:00:00Z"),
        message("V1", "2026-03-01T09:02:00Z", kind="audio", mime="audio/ogg",
                file="whatsapp/123456/2026-03/V1.ogg", sha256="bb"),
    )  # fmt: skip
    report = wa.importer(MediaReader(None, None)).run()
    assert report.media_waiting == 2 and report.media_read == 0
    assert "wird noch ausgewertet" in wa.note()
    assert "waiting" in report.summary()
    # with the tools the same files are read later
    report = wa.importer().run()
    assert report.media_read == 2 and "wird noch ausgewertet" not in wa.note()


def test_budget_and_daily_limit(wa: Setup) -> None:
    for n in range(3):
        wa.store_file(f"whatsapp/123456/2026-03/P{n}.png", PNG + bytes([n]))
        wa.emit(picture(f"P{n}", f"2026-03-01T09:0{n}:00Z", name=f"P{n}.png", sha=f"s{n}"))
    report = wa.importer(look_limit=2).run()
    assert report.media_read == 2 and report.media_waiting == 1
    assert "daily limit of 2 pictures" in report.summary()
    report = wa.importer(look_limit=2).run()  # the same day: nothing more
    assert report.media_read == 0 and wa.looker.images == 2
    report = wa.importer().run(budget=-1)  # no time left: the file waits
    assert report.media_read == 0 and report.media_waiting == 1


def test_failed_reads_are_retried_three_times(wa: Setup) -> None:
    class Broken(FakeLooker):
        def image(self, data: bytes) -> ImageReading:
            self.images += 1
            raise RuntimeError("cannot read")

    looker = Broken()
    wa.store_file("whatsapp/123456/2026-03/P1.png", PNG)
    wa.emit(picture("P1", "2026-03-01T09:00:00Z"))
    for _ in range(5):
        wa.importer(MediaReader(looker, None)).run()
    assert looker.images == 3
    assert "Auswertung fehlgeschlagen" in wa.note()


def test_subscription_limit_is_not_a_failure(wa: Setup) -> None:
    from lifeos.agents.team import AgentBlocked

    class Limited(FakeLooker):
        def image(self, data: bytes) -> ImageReading:
            raise AgentBlocked("subscription limit until 15:00")

    wa.store_file("whatsapp/123456/2026-03/P1.png", PNG)
    wa.emit(picture("P1", "2026-03-01T09:00:00Z"))
    report = wa.importer(MediaReader(Limited(), None, later=(AgentBlocked,))).run()
    assert report.media_waiting == 1 and report.media_failed == 0
    assert "subscription limit" in report.summary()
    assert json.loads((wa.vault_root / MEDIA).read_text(encoding="utf-8")) == {}


def test_the_built_reader_treats_a_blocked_model_as_later(settings, vault_root: Path) -> None:
    from lifeos.agents.team import AgentBlocked
    from lifeos.connectors.whatsapp.setup import build_reader

    reader, _ = build_reader(settings, Vault.open(vault_root))
    assert reader.later == (AgentBlocked,)


def test_edit_revoke_and_late_media(wa: Setup) -> None:
    wa.emit(
        message("A1", "2026-03-01T09:00:00Z", "tpyo"),
        message("A2", "2026-03-01T09:01:00Z", "secret"),
        message("P1", "2026-03-01T09:02:00Z", kind="image", mime="image/jpeg",
                media_error="download failed with status code 404"),
    )  # fmt: skip
    wa.importer().run()
    assert "bei WhatsApp nicht mehr abrufbar" in wa.note()
    wa.store_file("whatsapp/123456/2026-03/P1.png", PNG)
    wa.emit(
        {"op": "edit", "id": "A1", "text": "typo"},
        {"op": "revoke", "id": "A2"},
        {"op": "media", "id": "P1", "file": "whatsapp/123456/2026-03/P1.png", "sha256": "aa"},
    )
    wa.importer().run()
    note = wa.note()
    assert "typo" in note and "tpyo" not in note and "· bearbeitet" in note
    assert "secret" not in note
    assert "nicht mehr abrufbar" not in note and "> E = mc^2" in note


def test_foreign_note_is_kept(wa: Setup) -> None:
    target = wa.vault_root / KB / "Study group" / "2026-03.md"
    target.parent.mkdir(parents=True)
    target.write_text("# my own note\n", encoding="utf-8")
    wa.emit(message("A1", "2026-03-01T09:00:00Z", "hello"))
    report = wa.importer().run()
    assert report.errors and target.read_text(encoding="utf-8") == "# my own note\n"


def test_one_import_at_a_time(wa: Setup) -> None:
    importer = wa.importer()
    with importer._locked(), pytest.raises(Busy):
        wa.importer().run()
    assert wa.importer().run().messages == 0  # the lock is gone afterwards


# -- export -------------------------------------------------------------------------

ANDROID = """01.03.26, 10:00 - Nachrichten und Anrufe sind Ende-zu-Ende-verschlüsselt.
01.03.26, 10:00 - Alex Example: Exam is on Friday
second line
01.03.26, 10:02 - Sam Sample: IMG-20260301-WA0001.png (Datei angehängt)
from the lecture
01.03.26, 10:03 - Sam Sample: <Medien ausgeschlossen>
01.03.26, 10:04 - Sam Sample: PTT-20260301-WA0002.opus (Datei angehängt)
01.03.26, 10:05 - Alex Example: Diese Nachricht wurde gelöscht.
01.03.26, 10:06 - Alex Example: fixed <Diese Nachricht wurde bearbeitet.>
"""

IOS = (
    "[01.03.26, 10:00:05] Study group: ‎Nachrichten und Anrufe sind verschlüsselt.\n"
    "[01.03.26, 10:00:07] Alex Example: Exam is on Friday\n"
    "‎[01.03.26, 10:02:00] Sam Sample: ‎<Anhang: 00000003-PHOTO-2026-03-01.jpg>\n"
    "[01.03.26, 10:03:00] Sam Sample: ‎Bild weggelassen\n"
)


def test_parse_export_android_and_ios() -> None:
    tz = ZoneInfo(TZ)
    rows = parse_export(ANDROID, tz)
    assert [r["text"] for r in rows] == [
        "Exam is on Friday\nsecond line", "from the lecture", "", "", "fixed",
    ]  # fmt: skip
    assert rows[0]["time"] == "2026-03-01T09:00:00Z" and rows[0]["sender_name"] == "Alex Example"
    assert rows[1]["attachment"] == "IMG-20260301-WA0001.png"
    assert rows[2]["omitted"] and rows[3]["attachment"].endswith(".opus")
    rows = parse_export(IOS, tz)
    assert [r["text"] for r in rows] == ["Exam is on Friday", "", ""]
    assert rows[0]["time"] == "2026-03-01T09:00:07Z"
    assert rows[1]["attachment"] == "00000003-PHOTO-2026-03-01.jpg" and rows[2]["omitted"]


def export_zip(tmp_path: Path, text: str = ANDROID) -> Path:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as bundle:
        bundle.writestr("WhatsApp Chat mit Study group.txt", text)
        bundle.writestr("IMG-20260301-WA0001.png", PNG)
        bundle.writestr("PTT-20260301-WA0002.opus", b"OggS-voice")
    path = tmp_path / "export.zip"
    path.write_bytes(data.getvalue())
    return path


def test_export_alone_fills_the_notes_and_reads_the_media(wa: Setup, tmp_path: Path) -> None:
    report = wa.importer().import_export(export_zip(tmp_path), "Study group", budget=None)
    assert report.messages == 5 and report.media_read == 2
    note = wa.note()
    assert "**10:00 · Alex Example**" in note and "second line" in note
    assert "> E = mc^2" in note and "> Treffen wir uns um drei?" in note
    assert "Datei nicht im Export enthalten" in note
    # the same export again adds nothing
    again = wa.importer().import_export(export_zip(tmp_path), "Study group", budget=None)
    assert again.messages == 0 and wa.looker.images == 1


DESKTOP = """Nachrichten und Anrufe sind Ende-zu-Ende-verschlüsselt.
[3/1/26, 10:00:05 AM] - +43 000 0000001 hat die Gruppe erstellt.
[3/1/26, 10:00:40 AM] +43 000 0000001: Exam is on Friday
second line
[3/1/26, 10:02:20 AM] +43 000 0000002: <Bild ausgelassen> from the lecture
[3/1/26, 10:03:00 AM] +43 000 0000002: [Weitergeleitet] <Dokument ausgelassen> Slides week 1.pdf
[3/1/26, 10:04:00 AM] +43 000 0000002: <Sticker ausgelassen>
[3/1/26, 10:05:00 AM] Sam Sample: Abstimmung: Pizza?
    - Ja
    - Nein
[3/1/26, 1:06:00 PM] Du: thanks @~Alex Example for the notes of today
[3/1/26, 1:07:00 PM] Du: Diese Nachricht wurde gelöscht
[3/1/26, 1:08:00 PM] Sam Sample: <message_history_notice-Nachricht>
"""


def test_parse_text_export_without_media() -> None:
    rows = parse_export(DESKTOP, ZoneInfo(TZ))
    assert [r.get("kind", "text") for r in rows] == ["text", "image", "document", "poll", "text"]
    assert rows[0]["time"] == "2026-03-01T09:00:40Z" and rows[0]["text"].endswith("second line")
    assert rows[1]["text"] == "from the lecture" and rows[1]["omitted"]
    assert rows[2]["filename"] == "Slides week 1.pdf" and rows[2]["text"] == ""
    assert rows[3]["text"] == "Pizza?\n- Ja\n- Nein"
    assert rows[4]["from_me"] and rows[4]["time"] == "2026-03-01T12:06:00Z"


def test_text_export_merges_with_the_listener(wa: Setup, tmp_path: Path) -> None:
    wa.store_file("whatsapp/123456/2026-03/P1.png", PNG)
    wa.emit(
        picture("L2", "2026-03-01T09:02:20Z", text="from the lecture", sender_name="Sam"),
        message("L5", "2026-03-01T12:06:00Z", "thanks @43000000001 for the notes of today",
                from_me=True, sender_name="Me"),
    )  # fmt: skip
    wa.importer().run()
    export = tmp_path / "chat.txt"
    export.write_text(DESKTOP, encoding="utf-8")
    report = wa.importer().import_export(export, GROUP, budget=None)
    assert report.merged == 2 and report.messages == 3
    note = wa.note()
    assert note.count("from the lecture") == 1 and note.count("for the notes of today") == 1
    assert "> E = mc^2" in note  # the picture of the listener, not the placeholder
    assert "*Slides week 1.pdf: Datei nicht im Export enthalten*" in note
    assert "**Umfrage:** Pizza?" in note
    assert "**10:00 · +43 000 0000001**" in note  # nobody knows this number's name yet
    assert "+43 000 0000002" not in note.split("from the lecture")[0].split("10:02")[1]


def test_files_saved_by_hand_fill_the_gaps(wa: Setup, tmp_path: Path) -> None:
    wa.store_file("whatsapp/123456/2026-03/P0.png", PNG)
    wa.emit(
        picture("P0", "2026-03-01T08:00:00Z", name="P0.png", sha=hashlib.sha256(PNG).hexdigest()),
        message("D1", "2026-03-01T09:03:00Z", kind="document", mime="application/pdf",
                filename="Übung für Woche 1.txt", media_error="410"),
        message("P1", "2026-03-01T09:02:20Z", kind="image", mime="image/jpeg",
                media_error="404"),
    )  # fmt: skip
    wa.importer().run()
    folder = tmp_path / "saved"
    folder.mkdir()
    (folder / "bung fur Woche 1.txt").write_text("exercise text", encoding="utf-8")
    (folder / "WhatsApp Image 2026-03-01 at 10.02.20.png").write_bytes(PNG + b"1")
    (folder / "WhatsApp Image 2026-03-01 at 09.00.00.png").write_bytes(PNG)  # already there
    (folder / "holiday.png").write_bytes(PNG + b"2")
    report = wa.importer().attach_files(folder, GROUP, budget=None)
    assert report.merged == 2 and report.media_read == 2
    assert report.unmatched == ["holiday.png"]
    note = wa.note()
    assert "nicht mehr abrufbar" not in note and "> exercise text" in note
    assert wa.looker.images == 2


def test_export_and_listener_are_merged(wa: Setup, tmp_path: Path) -> None:
    sha = hashlib.sha256(PNG).hexdigest()
    wa.emit(
        message("L1", "2026-03-01T09:00:40Z", "Exam is on Friday\nsecond line"),
        # the listener could not load the picture any more
        message("L2", "2026-03-01T09:02:20Z", "from the lecture", kind="image",
                mime="image/png", media_error="404", sender="222@s.whatsapp.net",
                sender_name="sam :)"),
        message("L9", "2026-03-01T09:30:00Z", "only live"),
    )  # fmt: skip
    wa.importer().run()
    report = wa.importer().import_export(export_zip(tmp_path), GROUP, budget=None)
    assert report.merged == 2 and report.messages == 3
    store = json.loads((wa.vault_root / STORE).read_text(encoding="utf-8"))
    messages = store["groups"][GROUP]["messages"]
    assert messages["L2"]["sha256"] == sha and "media_error" not in messages["L2"]
    note = wa.note()
    assert note.count("Exam is on Friday") == 1 and note.count("from the lecture") == 1
    assert "**10:02 · Sam Sample**" in note  # the contact name of the export wins
    assert "only live" in note and "> E = mc^2" in note


def test_export_before_the_listener_knows_the_group(wa: Setup, tmp_path: Path) -> None:
    wa.importer().import_export(export_zip(tmp_path), "Study group", budget=None)
    wa.emit(
        message("L1", "2026-03-01T09:00:40Z", "Exam is on Friday\nsecond line"),
        message("L9", "2026-03-01T09:30:00Z", "only live"),
    )
    wa.importer().run()
    store = json.loads((wa.vault_root / STORE).read_text(encoding="utf-8"))
    assert list(store["groups"]) == [GROUP]
    note = wa.note()
    assert note.count("Exam is on Friday") == 1 and "only live" in note and "fixed" in note


def test_normal_ignores_marks_and_mentions() -> None:
    assert normal("hi  @⁨Alex⁩ ‎there") == normal("hi @436601234567 there")


# -- media reader ---------------------------------------------------------------------


def test_reader_documents_and_scans(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lifeos.core.extract import Extracted

    looker = FakeLooker()
    reader = MediaReader(looker, None)
    text = tmp_path / "notes.txt"
    text.write_text("plain notes", encoding="utf-8")
    assert reader.read(text).text == "plain notes"
    sheet = tmp_path / "table.xlsx"
    sheet.write_bytes(b"PK")
    assert reader.read(sheet).status == "skipped"
    scan = tmp_path / "scan.pdf"
    scan.write_bytes(b"%PDF-1.4")
    monkeypatch.setattr(
        "lifeos.core.extract.media.to_markdown", lambda name, data: Extracted("", 2, True)
    )
    reading = reader.read(scan)
    assert reading.text.startswith("## Page 1") and reading.model_calls == 1 and looker.pdfs == 1
    with pytest.raises(Unavailable):
        MediaReader(None, None).read(scan)
    voice = tmp_path / "v.opus"
    voice.write_bytes(b"x")
    with pytest.raises(Unavailable):
        reader.read(voice)
    assert kind_of("a.JPG") == "image" and kind_of("x", "audio/ogg; codecs=opus") == "audio"
    assert kind_of("clip.mp4") == "video" and kind_of("a.heic", "image/heic") == "document"


def test_file_route_serves_only_whatsapp_files(client, settings) -> None:
    files = FileStore.open(settings.files_dir)
    target = files.resolve("whatsapp/123456/2026-03/P1.png")
    target.parent.mkdir(parents=True)
    target.write_bytes(PNG)
    (files.root / "certificates").mkdir()
    (files.root / "certificates" / "secret.pdf").write_bytes(b"%PDF")
    assert client.get("/api/whatsapp/file/123456/2026-03/P1.png").content == PNG
    assert client.get("/api/whatsapp/file/%2e%2e/certificates/secret.pdf").status_code == 404
    assert client.get("/api/whatsapp/file/123456/nothing.png").status_code == 404
