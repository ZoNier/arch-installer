"""Bootloader, initramfs, LUKS and Plymouth configuration."""
from __future__ import annotations

import re
from pathlib import Path

from .runner import run
from .system_utils import _write


def _crypt_backing_device(mapper_name: str) -> str:
    result = run(["cryptsetup", "status", mapper_name])
    match = re.search(r"(?m)^\s*device:\s*(\S+)\s*$", result.stdout)
    if not match:
        raise RuntimeError(f"Could not determine the backing device for {mapper_name}.")
    return match.group(1)


def _luks_uuid(mapper_name: str) -> str:
    device = _crypt_backing_device(mapper_name)
    result = run(["cryptsetup", "luksUUID", device])
    value = result.stdout.strip()
    if not re.fullmatch(r"[0-9a-fA-F-]{32,36}", value):
        raise RuntimeError(f"Could not determine a valid LUKS UUID for {mapper_name}.")
    return value


def _configure_luks_initramfs(root: str, target: Path, *, separate_home: bool) -> str:
    config = target / "etc/mkinitcpio.conf"
    if not config.is_file():
        raise RuntimeError("LUKS2 is enabled but /etc/mkinitcpio.conf is missing.")
    text = config.read_text(encoding="utf-8")
    match = re.search(r"(?m)^HOOKS=\(([^)]*)\)\s*$", text)
    if not match:
        raise RuntimeError("Could not safely locate the HOOKS array for LUKS2.")
    hooks = match.group(1).split()
    if "systemd" not in hooks:
        raise RuntimeError("LUKS2 setup requires the systemd mkinitcpio hook.")
    if "sd-encrypt" not in hooks:
        insert_at = hooks.index("block") + 1 if "block" in hooks else hooks.index("systemd") + 1
        hooks.insert(insert_at, "sd-encrypt")
    replacement = "HOOKS=(" + " ".join(hooks) + ")"
    text = text[:match.start()] + replacement + text[match.end():]
    config.write_text(text, encoding="utf-8")

    root_uuid = _luks_uuid("cryptroot")
    crypttab_lines = []
    if separate_home:
        home_uuid = _luks_uuid("crypthome")
        crypttab_lines.append(
            f"crypthome UUID={home_uuid} none luks,x-initrd.attach\n"
        )
    _write(target, "/etc/crypttab", "".join(crypttab_lines))
    run(["arch-chroot", root, "mkinitcpio", "-P"], stream_output=True)
    return root_uuid


def _boot_options(
    root_uuid: str,
    *,
    root_luks_uuid: str | None = None,
    nvidia_driver_active: bool = False,
    plymouth_enabled: bool = False,
) -> str:
    if root_luks_uuid:
        options = (
            f"rd.luks.name={root_luks_uuid}=cryptroot "
            "root=/dev/mapper/cryptroot rw"
        )
    else:
        options = f"root=UUID={root_uuid} rw"
    if nvidia_driver_active:
        options += " nvidia_drm.modeset=1"
    if plymouth_enabled:
        options += (
            " quiet splash loglevel=3"
            " systemd.show_status=false rd.systemd.show_status=false"
            " udev.log_level=3 rd.udev.log_level=3"
            " vt.global_cursor_default=0"
        )
    return options


def _configure_nvidia_initramfs(root: str, target: Path, gpu_text: str) -> None:
    config = target / "etc/mkinitcpio.conf"
    if not config.is_file():
        raise RuntimeError("NVIDIA driver was installed but mkinitcpio.conf is missing.")
    text = config.read_text(encoding="utf-8")
    modules_match = re.search(r"(?m)^MODULES=\(([^)]*)\)\s*$", text)
    hooks_match = re.search(r"(?m)^HOOKS=\(([^)]*)\)\s*$", text)
    if not modules_match or not hooks_match:
        raise RuntimeError("Could not safely locate MODULES/HOOKS arrays in mkinitcpio.conf.")

    modules = modules_match.group(1).split()
    required_modules = ["nvidia", "nvidia_modeset", "nvidia_uvm", "nvidia_drm"]
    lower_gpu = gpu_text.lower()
    if "intel" in lower_gpu:
        required_modules.append("i915")
    if "advanced micro devices" in lower_gpu or re.search(r"\b(?:amd|ati)\b", lower_gpu):
        required_modules.append("amdgpu")
    for module in required_modules:
        if module not in modules:
            modules.append(module)

    hooks = [hook for hook in hooks_match.group(1).split() if hook != "kms"]
    modules_replacement = "MODULES=(" + " ".join(modules) + ")"
    hooks_replacement = "HOOKS=(" + " ".join(hooks) + ")"
    text = text[:modules_match.start()] + modules_replacement + text[modules_match.end():]
    hooks_match = re.search(r"(?m)^HOOKS=\(([^)]*)\)\s*$", text)
    text = text[:hooks_match.start()] + hooks_replacement + text[hooks_match.end():]
    config.write_text(text, encoding="utf-8")
    run(["arch-chroot", root, "mkinitcpio", "-P"], stream_output=True)


def _configure_plymouth(root: str, target: Path) -> None:
    config = target / "etc/mkinitcpio.conf"
    if not config.is_file():
        raise RuntimeError("Plymouth was selected but /etc/mkinitcpio.conf is missing.")
    text = config.read_text(encoding="utf-8")
    match = re.search(r"(?m)^HOOKS=\(([^)]*)\)\s*$", text)
    if not match:
        raise RuntimeError("Could not safely locate the HOOKS array in mkinitcpio.conf.")
    hooks = match.group(1).split()
    if "plymouth" not in hooks:
        insert_at = hooks.index("block") if "block" in hooks else (
            hooks.index("filesystems") if "filesystems" in hooks else -1
        )
        if insert_at < 0:
            raise RuntimeError("No safe insertion point for the Plymouth initramfs hook.")
        hooks.insert(insert_at, "plymouth")
    replacement = "HOOKS=(" + " ".join(hooks) + ")"
    text = text[:match.start()] + replacement + text[match.end():]
    config.write_text(text, encoding="utf-8")
    run(["arch-chroot", root, "mkinitcpio", "-P"], stream_output=True)


def _root_device_from_fstab(fstab: str, root: str) -> str:
    """Resolve the source mounted at target / from generated fstab."""
    for line in fstab.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split()
        if len(fields) >= 2 and fields[1] == "/":
            source = fields[0]
            if source.startswith("UUID="):
                # Resolve the UUID back to a device for blkid's UUID query.
                result = run(["blkid", "-U", source.removeprefix("UUID=")], check=False)
                if result.returncode == 0:
                    return result.stdout.strip()
            return source
    raise RuntimeError("Generated fstab has no root mount entry.")
