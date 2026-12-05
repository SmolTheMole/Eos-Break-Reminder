"""Create Start-menu (and optionally desktop) shortcuts that carry the Eos icon.

    py -m eos --make-shortcut            Start menu + desktop
    py -m eos --make-shortcut start      Start menu only

Uses PowerShell's built-in WScript.Shell, so nothing extra is installed.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

from . import autostart
from .ui_common import ASSETS


def _q(s: str) -> str:
    """Quote for a PowerShell single-quoted string."""
    return "'" + s.replace("'", "''") + "'"


def target_spec() -> Tuple[str, str, str, str]:
    """(target exe, arguments, working dir, icon file) for the shortcut."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable)
        return str(exe), "", str(exe.parent), str(exe)
    args = autostart.launch_args(console=False)          # [pythonw, run_eos.pyw]
    launcher = Path(args[1])
    return args[0], '"%s"' % args[1], str(launcher.parent), str(ASSETS / "eos.ico")


def build_script(where: List[str]) -> str:
    """PowerShell that writes Eos.lnk into each place in `where` ('start', 'desktop')."""
    target, arguments, workdir, icon = target_spec()
    lines = [
        "$ErrorActionPreference = 'Stop'",
        "$sh = New-Object -ComObject WScript.Shell",
        "function Make($dir) {",
        "  New-Item -ItemType Directory -Force -Path $dir | Out-Null",
        "  $lnk = Join-Path $dir 'Eos.lnk'",
        "  $s = $sh.CreateShortcut($lnk)",
        f"  $s.TargetPath = {_q(target)}",
        f"  $s.Arguments = {_q(arguments)}",
        f"  $s.WorkingDirectory = {_q(workdir)}",
        f"  $s.IconLocation = {_q(icon + ',0')}",
        "  $s.Description = 'Eos break reminder'",
        "  $s.Save()",
        "  Write-Output ('created ' + $lnk)",
        "}",
    ]
    if "start" in where:
        lines.append("Make ([Environment]::GetFolderPath('Programs'))")
    if "desktop" in where:
        lines.append("Make ([Environment]::GetFolderPath('Desktop'))")
    return "\n".join(lines)


def create(where: List[str]) -> int:
    if sys.platform != "win32":
        print("Shortcuts can only be created on Windows.")
        return 1
    ps = build_script(where)
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps],
            capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"Could not run PowerShell: {exc}")
        return 1
    out = (r.stdout or "").strip()
    if r.returncode != 0:
        print("Could not create the shortcut:\n" + ((r.stderr or "").strip() or out))
        return r.returncode
    print(out)
    print("Done. Search 'Eos' in the Start menu; right-click it there for Pin to Start / Pin to taskbar.")
    return 0
