"""Where to apply, the postal address and the contact person: looked up before anybody
writes, put into the letter by the code, shown to the owner; and the short ticket comment."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_application_candidates import pair, summary, text  # noqa: F401 - a fixture
from test_application_circle import Script, World, applied, fresh, letter
from test_application_writer import FOLDER
from test_application_writer import vault as vault  # noqa: F401 - the writer's vault fixture

from lifeos.agents.comments import DEFAULT_TEXTS, Texts, agent_of
from lifeos.core.vault import Vault
from lifeos.modules.applications import circle as circle_module
from lifeos.modules.applications.candidates import Candidates, read_choice
from lifeos.modules.applications.circle_parts import Assignment, Brief
from lifeos.modules.applications.facts import (
    FACTS_FILE,
    MAX_HEADS_UP,
    ApplyPage,
    ContactPerson,
    Facts,
    PostalAddress,
    addressed,
    facts_lines,
    heads_up,
    read_facts,
    settled,
)
from lifeos.modules.sent.service import addressed_to

SITE = "https://www.beispiel.example"


def found(street: str = "Musterstraße 1", contact: str = "confirmed") -> Facts:
    return Facts(
        apply=ApplyPage(status="confirmed", url=f"{SITE}/jobs/7", source=f"{SITE}/jobs/7"),
        address=PostalAddress(status="confirmed", source=f"{SITE}/impressum",
                              lines=["Beispiel AG", street, "8010 Graz"]),
        contact=ContactPerson(status=contact, source=f"{SITE}/jobs/7", name="Anna Muster",  # type: ignore[arg-type]
                              line="z. Hd. Frau Anna Muster",
                              salutation="Sehr geehrte Frau Muster,"),
    )  # fmt: skip


RECIPIENT = ["Beispiel AG", "z. Hd. Frau Anna Muster", "Musterstraße 1", "8010 Graz"]


@pytest.fixture
def world(vault: Vault, tmp_path: Path) -> World:  # noqa: F811
    return World(vault, tmp_path)


def looked_up(*facts: Facts, **queues) -> Script:
    llm = Script(**queues)
    llm.facts = list(facts or (found(),))
    return llm


# -- how sure a fact is --------------------------------------------------------------------------


def test_nothing_is_confirmed_without_a_page_of_the_company() -> None:
    facts = found()
    facts.address.source = ""
    facts.contact.source = "https://www.karriere.at/jobs/1"
    out = settled(facts)
    assert out.address.status == "uncertain" and out.contact.status == "uncertain"
    assert out.apply.status == "confirmed"
    # a value that is missing was not found, whatever the model says
    assert settled(Facts(address=PostalAddress(status="confirmed"))).address.status == "not_found"


@pytest.mark.parametrize("url", ["https://www.devjobs.at/job/1", "https://at.linkedin.com/jobs/1",
                                 "javascript:alert(1)", "ftp://beispiel.example/x"])  # fmt: skip
def test_a_job_board_is_never_the_page_to_apply_on(url: str) -> None:
    page = settled(Facts(apply=ApplyPage(status="confirmed", url=url, source=url))).apply
    assert (page.url, page.status) == ("", "not_found")


def test_an_english_letter_gets_the_address_but_no_german_salutation() -> None:
    out = addressed(letter().letter, found(), "en")
    assert out.recipient == ["Beispiel AG", "Musterstraße 1", "8010 Graz"]
    assert out.salutation == letter().letter.salutation


def test_the_lines_on_the_ticket_link_the_source_and_say_how_sure_it_is() -> None:
    facts = found(contact="uncertain")
    facts.contact.note = "Nur in der [Anzeige](https://evil.example) genannt."
    apply, address, contact = facts_lines(settled(facts), Texts())
    assert f"({SITE}/jobs/7)" in apply and "✅" in apply
    assert "Beispiel AG, Musterstraße 1, 8010 Graz" in address and f"({SITE}/impressum)" in address
    assert "Anna Muster" in contact and "⚠️" in contact and "[Anzeige](" not in contact
    career = Facts(apply=ApplyPage(url=f"{SITE}/karriere", status="not_found"))
    line = facts_lines(settled(career), Texts())[0]
    assert f"[career page]({SITE}/karriere)" in line and "❌" in line


def test_every_text_of_a_status_exists() -> None:
    for status in ("confirmed", "uncertain", "not_found", "owner"):
        assert f"facts_{status}" in DEFAULT_TEXTS


# -- in a run ------------------------------------------------------------------------------------


def test_the_code_addresses_the_letter_and_the_facts_stay_with_the_application(
    world: World,
) -> None:
    llm = looked_up()
    world.run(llm)
    sent = world.sent_draft()["letter"]
    assert sent["recipient"] == RECIPIENT and sent["salutation"] == "Sehr geehrte Frau Muster,"
    stored = read_facts(world.vault, FOLDER)
    assert stored is not None and stored.address.source == f"{SITE}/impressum"
    assert "<posting>" in llm.lookups[0] and len(llm.lookups) == 1
    assert "Musterstraße 1" in llm.prompts("WriterLetter")[0]
    assert "give no point on them" in llm.prompts("ReviewNotes")[0]
    assert world.now("research").fields["facts"] == dict.fromkeys(
        ("apply", "address", "contact"), "confirmed")  # fmt: skip


def test_the_ticket_comment_is_short_and_links_the_full_report(world: World) -> None:
    revision = fresh().model_copy(update={"heads_up": [f"Punkt {i}" for i in range(9)]})
    world.run(looked_up(Revision=[revision]))
    comment = world.gh.comments[-1][1]
    assert "**Apply here:**" in comment and f"({SITE}/impressum)" in comment
    assert "Notes.md" in comment
    assert comment.count("- Punkt") == MAX_HEADS_UP
    # the review stays in the full report
    assert "Einstieg konkreter" in world.report and "Einstieg konkreter" not in comment
    assert "Application circle" not in comment


def test_an_address_the_owner_changed_by_hand_stays(world: World) -> None:
    world.run(looked_up())
    path = world.vault.resolve(f"{FOLDER}/draft.json")
    changed = json.loads(path.read_text(encoding="utf-8"))
    changed["letter"]["recipient"] = ["Beispiel AG", "Nebengasse 2", "8020 Graz"]
    path.write_text(json.dumps(changed), encoding="utf-8")
    world.gh.add_comment("I1", "Bitte kürzer.")
    world.again()
    world.run(looked_up(Brief=[Brief(assignments=[Assignment(number=1, agent="writer", why="x")])],
                        WriterLetter=[letter(feedback=[applied(1)])]))  # fmt: skip
    sent = world.sent_draft()["letter"]
    assert sent["recipient"] == ["Beispiel AG", "Nebengasse 2", "8020 Graz"]
    assert sent["salutation"] == "Sehr geehrte Frau Muster,"
    assert (
        "The letter keeps your own version: Beispiel AG, Nebengasse 2" in world.gh.comments[-1][1]
    )


def test_heads_up_are_few_and_short() -> None:
    out = heads_up(["- Eins", "", "x" * 500, *("y" for _ in range(9))])
    assert out[0] == "Eins" and len(out) == MAX_HEADS_UP and len(out[1]) == 200


# -- two candidates ------------------------------------------------------------------------------


def test_heads_ups_come_only_after_the_choice(
    vault: Vault, tmp_path: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:  # fmt: skip
    pair(vault, "1")
    pair(vault, "2")
    monkeypatch.setattr(circle_module.random, "sample", lambda seq, k: list(seq)[:k])
    world = World(vault, tmp_path)
    one, two = (fresh().model_copy(update={"heads_up": [f"Hinweis {n}"]}) for n in "AB")
    llm = looked_up(Revision=[one, two])
    world.run(llm)
    assert len(llm.lookups) == 1  # both candidates carry the same address
    for key in ("1", "2"):
        final = json.loads(text(vault, f"{FOLDER}/candidates/{key}/final.json"))
        assert final["letter"]["recipient"] == RECIPIENT
    comment = world.gh.comments[-1][1]
    assert "Musterstraße 1" in comment and "Hinweis" not in comment

    told: list[tuple[int, str]] = []
    page = Candidates(vault, on_choice=lambda n, body: told.append((n, body)))
    assert "Hinweis" not in json.dumps(page.state(FOLDER), ensure_ascii=False)
    page.rate(FOLDER, "1", 4)
    page.rate(FOLDER, "2", 3)
    assert not told
    page.choose(FOLDER, "2", "clear")
    assert told[0][0] == 1 and "- Hinweis B" in told[0][1] and "Hinweis A" not in told[0][1]
    # not the writer's marker: that one says up to where it has read the owner's comments
    assert agent_of(told[0][1]) == "application-choice"
    page.choose(FOLDER, "2", "close")  # only the margin changed
    assert len(told) == 1

    def broken(number: int, body: str) -> None:
        raise RuntimeError("GitHub is down")

    page.on_choice = broken
    assert page.choose(FOLDER, "1", "clear")["chosen"] == "1"
    assert read_choice(vault, FOLDER)["chosen"] == "1"


# -- the page of sent applications ---------------------------------------------------------------


def test_the_send_page_vouches_only_for_what_was_sent(world: World) -> None:
    world.run(looked_up())
    record = {"folder": FOLDER, "recipient": RECIPIENT, "contact": "Frau Anna Muster"}
    to = addressed_to(world.vault, record)
    assert to["apply"]["url"] == f"{SITE}/jobs/7"
    assert to["address"]["text"] == "Beispiel AG, Musterstraße 1, 8010 Graz"
    assert (to["address"]["status"], to["contact"]["status"]) == ("confirmed", "confirmed")
    own = addressed_to(world.vault, record | {"recipient": ["Beispiel AG", "Nebengasse 2"],
                                              "contact": ""})  # fmt: skip
    assert own["address"]["status"] == "owner" and own["address"]["source"] == ""
    # sent before the facts were looked up
    world.vault.resolve(f"{FOLDER}/{FACTS_FILE}").unlink()
    old = addressed_to(world.vault, record)
    assert old["apply"] is None and old["address"]["status"] == ""
    assert old["address"]["text"] == "Beispiel AG, Musterstraße 1, 8010 Graz"
