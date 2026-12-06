"""Build the WhatsApp import and its media reader from the settings."""

from __future__ import annotations

from lifeos.connectors.whatsapp.sync import WhatsAppImport
from lifeos.core.config import Settings
from lifeos.core.extract.media import MediaReader, ModelLooker, Whisper
from lifeos.core.files import FileStore
from lifeos.core.vault import Vault

AGENT = "whatsapp-media"  # agents/whatsapp-media.md: the model that reads pictures
DEFAULT_LOOKS = 300  # pictures per day when the agent file names no daily_limit


def build_reader(settings: Settings, vault: Vault) -> tuple[MediaReader, int | None]:
    """The reader for pictures (model of the agent file) and voice messages (Whisper), and
    the agent's daily limit of pictures."""
    from lifeos.agents.config import load_config
    from lifeos.agents.team import AgentBlocked
    from lifeos.agents.workflows import build_llm_factory

    looker, limit = None, None
    agent = load_config(vault).agents.get(AGENT)
    if agent is not None:
        effort = agent.raw.get("effort") or "low"
        if isinstance(effort, dict):
            effort = effort.get("read", "low")
        looker = ModelLooker(
            build_llm_factory(settings)(agent),
            str(effort),
            str(agent.raw.get("language") or ""),
            agent.section("Regeln") or "",
        )
        limit = int(agent.raw.get("daily_limit", DEFAULT_LOOKS))
    transcribe = None
    if settings.whatsapp_whisper_model and settings.state_dir and Whisper.installed():
        transcribe = Whisper(settings.whatsapp_whisper_model, settings.state_dir / "whisper")
    reader = MediaReader(
        looker,
        transcribe,
        no_looker=f"pictures wait for agents/{AGENT}.md in the vault",
        no_transcriber="voice messages wait: speech recognition is not installed or switched off",
        later=(AgentBlocked,),  # the model's subscription limit: the picture is tried again
    )
    return reader, limit


def build_whatsapp(settings: Settings, vault: Vault, read_media: bool = True) -> WhatsAppImport:
    reader, limit = build_reader(settings, vault) if read_media else (None, None)
    events = settings.state_dir / "whatsapp" / "events" if settings.state_dir else None
    return WhatsAppImport(
        vault,
        FileStore.open(settings.files_dir),
        events,
        reader,
        settings.whatsapp_dir,
        settings.timezone,
        settings.public_url or "",
        limit,
    )
