"""Subprocess wrapper: argument arrays only, no shell execution."""
from __future__ import annotations
import logging
import subprocess
from collections.abc import Sequence

LOG = logging.getLogger("arch_installer")


class CommandError(RuntimeError):
    pass


def run(args: Sequence[str], *, check: bool = True, capture: bool = True,
        input_text: str | None = None, env: dict[str, str] | None = None,
        cwd: str | None = None) -> subprocess.CompletedProcess:
    if not args or any(not isinstance(x, str) for x in args):
        raise ValueError("Command must be a non-empty sequence of strings.")
    LOG.info("Running command: %s", args[0])
    try:
        result = subprocess.run(
            list(args), check=False, text=True,
            stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
            stderr=subprocess.PIPE if capture else subprocess.DEVNULL,
            input=input_text, env=env, cwd=cwd,
        )
    except OSError as exc:
        raise CommandError(f"Cannot execute {args[0]}: {exc}") from exc
    if result.returncode:
        detail = (result.stderr or result.stdout or "").strip()
        LOG.error("%s exited with status %s: %s", args[0], result.returncode, detail[-1200:])
        if check:
            raise CommandError(f"{args[0]} failed (exit {result.returncode}): {detail[-1200:]}")
    else:
        LOG.info("Command completed: %s", args[0])
    return result
