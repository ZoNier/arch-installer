#!/usr/bin/env python3
"""Bootstrap the installer on the official Arch ISO using pacman only."""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys


def main() -> int:
    if os.geteuid() != 0:
        print("Run this installer as root from the official Arch ISO.", file=sys.stderr)
        return 1
    if sys.platform != "linux" or os.uname().machine != "x86_64":
        print("This installer currently supports x86_64 Linux only.", file=sys.stderr)
        return 1
    if not os.path.isfile("/etc/arch-release"):
        print("Run this installer from the official Arch Linux ISO.", file=sys.stderr)
        return 1
    if not os.path.isdir("/sys/firmware/efi"):
        print("UEFI boot is required. Reboot the ISO in UEFI mode.", file=sys.stderr)
        return 1

    missing = []
    if importlib.util.find_spec("textual") is None:
        missing.extend(["python", "python-textual"])
    if shutil.which("lspci") is None:
        missing.append("pciutils")
    if missing:
        pacman = shutil.which("pacman")
        if not pacman:
            print("pacman is required but was not found.", file=sys.stderr)
            return 1
        print("Installing official Arch packages: " + ", ".join(dict.fromkeys(missing)))
        result = subprocess.run(
            [pacman, "-Sy", "--needed", "--noconfirm", *dict.fromkeys(missing)],
            check=False,
        )
        if result.returncode:
            return result.returncode

    from arch_installer.app import main as run_installer
    run_installer()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
