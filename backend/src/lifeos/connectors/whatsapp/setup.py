"""Build the WhatsApp import from the settings."""

from __future__ import annotations

from lifeos.connectors.whatsapp.sync import WhatsAppImport
from lifeos.core.config import Settings
from lifeos.core.extract.media import MediaReader
from lifeos.core.files import FileStore
from lifeos.core.vault import Vault


def build_whatsapp(
    settings: Settings,
    vault: Vault,
    reader: MediaReader | None = None,
    look_limit: int | None = None,
) -> WhatsAppImport:
    """``reader`` and its daily limit of pictures come from the caller
    (:func:`lifeos.agents.media.build_reader`); without a reader no media is read."""
    events = settings.state_dir / "whatsapp" / "events" if settings.state_dir else None
    return WhatsAppImport(
        vault,
        FileStore.open(settings.files_dir),
        events,
        reader,
        settings.whatsapp_dir,
        settings.timezone,
        settings.public_url or "",
        look_limit,
    )
