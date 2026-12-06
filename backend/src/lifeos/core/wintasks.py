"""Windows scheduled tasks: what every ``install-autostart`` of the PC commands shares.

A task runs as the current user, without admin rights and without a console window. The
task's XML (triggers, command) stays with the feature that registers it.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


class AutostartError(RuntimeError):
    pass


def current_user() -> str:
    domain, user = os.environ.get("USERDOMAIN", ""), os.environ.get("USERNAME", "")
    if not user:
        raise AutostartError("cannot determine the Windows user (USERNAME is not set)")
    return f"{domain}\\{user}" if domain else user


def windowless_python() -> Path:
    """``pythonw.exe`` of the running environment, so no console window pops up."""
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    return pythonw if pythonw.exists() else exe


def schtasks(*args: str) -> str:
    proc = subprocess.run(["schtasks", *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise AutostartError((proc.stderr or proc.stdout).strip() or f"schtasks {args[0]} failed")
    return proc.stdout.strip()
