"""Extensions: code that lives outside this repository and plugs into LifeOS.

``LIFEOS_EXTENSIONS`` lists them as ``module:callable``; each callable gets the
:class:`~lifeos.core.config.Settings` and returns an :class:`Extension`. The module only
has to be importable (e.g. a folder on ``PYTHONPATH``); it may use everything the LifeOS
image ships. A broken extension is logged and skipped: LifeOS runs without it.

What an extension can contribute so far:

- ``job_sources``: job boards the worker collects itself (see
  :class:`lifeos.modules.jobsearch.source.JobSource`).
"""

from __future__ import annotations

import importlib
import logging
import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from lifeos.core.config import Settings

log = logging.getLogger("lifeos.extensions")


@dataclass
class Extension:
    name: str
    job_sources: list[Any] = field(default_factory=list)


def load_extensions(settings: Settings) -> list[Extension]:
    out: list[Extension] = []
    for spec in (s.strip() for s in settings.extensions.split(",")):
        if not spec:
            continue
        module_name, _, attr = spec.partition(":")
        try:
            factory = getattr(importlib.import_module(module_name), attr or "extension")
            ext = factory(settings)
            if not isinstance(ext, Extension):
                raise TypeError(f"{spec} returned {type(ext).__name__}, not Extension")
        except Exception:
            log.exception("extension %s could not be loaded; running without it", spec)
            continue
        log.info("extension %s loaded", ext.name)
        out.append(ext)
    return out


_loaded: dict[str, tuple[Extension, ...]] = {}
_lock = threading.Lock()


def extensions(settings: Settings) -> tuple[Extension, ...]:
    """The extensions of ``settings`` (loaded once per process and spec)."""
    with _lock:
        if settings.extensions not in _loaded:
            _loaded[settings.extensions] = tuple(load_extensions(settings))
        return _loaded[settings.extensions]


def extension_sources(settings: Settings) -> list[Any]:
    return [s for ext in extensions(settings) for s in ext.job_sources]
