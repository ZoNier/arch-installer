"""Low-level target-root file and mount inspection helpers."""
from __future__ import annotations

from pathlib import Path


def _write(root: Path, relative: str, content: str, mode: int = 0o644) -> None:
    path = root / relative.lstrip("/")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(mode)


def _mounts_below(root: str, mountpoints: list[str]) -> list[str]:
    """Return existing mountpoints at or below the installer target root."""
    prefix = root.rstrip("/") + "/"
    return sorted({
        point for point in mountpoints
        if point == root or point.startswith(prefix)
    })


def _secure_boot_enabled() -> bool:
    """Read the EFI SecureBoot variable without changing firmware state."""
    efivars = Path("/sys/firmware/efi/efivars")
    variables = list(efivars.glob("SecureBoot-*"))
    if not variables:
        return False
    try:
        data = variables[0].read_bytes()
    except OSError as exc:
        raise RuntimeError(f"Cannot inspect EFI SecureBoot state: {exc}") from exc
    if len(data) < 5:
        raise RuntimeError("EFI SecureBoot variable is malformed; refusing to guess.")
    return data[4] == 1
