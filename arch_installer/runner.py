"""Subprocess wrapper: argument arrays only, no shell execution."""
from __future__ import annotations

import logging
import subprocess
from collections.abc import Sequence

LOG = logging.getLogger("arch_installer")


class CommandError(RuntimeError):
    pass


def _stop_process(process: subprocess.Popen) -> None:
    """Reap a child process even when streaming or stdin handling fails."""
    poll = getattr(process, "poll", None)
    if callable(poll) and poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    for stream_name in ("stdin", "stdout"):
        stream = getattr(process, stream_name, None)
        if stream is not None and not stream.closed:
            stream.close()


def run(
    args: Sequence[str],
    *,
    check: bool = True,
    capture: bool = True,
    input_text: str | None = None,
    env: dict[str, str] | None = None,
    cwd: str | None = None,
    stream_output: bool = False,
    quiet: bool = False,
) -> subprocess.CompletedProcess:
    if not args or any(not isinstance(x, str) for x in args):
        raise ValueError("Command must be a non-empty sequence of strings.")
    display = " ".join(args[:3])
    if not quiet:
        LOG.info("Starting: %s", display)

    try:
        if stream_output:
            process = subprocess.Popen(
                list(args),
                text=True,
                encoding="utf-8",
                errors="strict",
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.PIPE if input_text is not None else None,
                env=env,
                cwd=cwd,
                bufsize=1,
            )
            try:
                if input_text is not None and process.stdin is not None:
                    process.stdin.write(input_text)
                    process.stdin.close()

                output_lines: list[str] = []
                assert process.stdout is not None
                for line in process.stdout:
                    line = line.rstrip()
                    if line:
                        output_lines.append(line)
                        LOG.info("%s", line)
                returncode = process.wait()
                result = subprocess.CompletedProcess(
                    list(args), returncode, "\n".join(output_lines), ""
                )
            finally:
                _stop_process(process)
        else:
            result = subprocess.run(
                list(args),
                check=False,
                text=True,
                encoding="utf-8",
                errors="strict",
                stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                stderr=subprocess.PIPE if capture else subprocess.DEVNULL,
                input=input_text,
                env=env,
                cwd=cwd,
            )
    except (OSError, UnicodeError) as exc:
        raise CommandError(f"Cannot execute {args[0]}: {exc}") from exc

    if result.returncode:
        detail = (result.stderr or result.stdout or "").strip()
        if check:
            if not quiet:
                LOG.error(
                    "%s exited with status %s: %s",
                    args[0], result.returncode, detail[-1200:],
                )
            raise CommandError(
                f"{args[0]} failed (exit {result.returncode}): {detail[-1200:]}"
            )
        if detail and not quiet:
            LOG.warning(
                "%s returned status %s: %s",
                args[0], result.returncode, detail[-500:],
            )
    elif not quiet:
        LOG.info("Completed: %s", display)
    return result
