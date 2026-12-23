"""Urwid-based keyboard interface for the Arch Installer."""
from __future__ import annotations

from .ui.application import InstallerApplication


def main() -> None:
    InstallerApplication().run()


if __name__ == "__main__":
    main()
