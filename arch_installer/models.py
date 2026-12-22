"""Typed configuration models and validation."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
import json
import re


PROFILES = (
    "AMD Desktop", "Intel Desktop", "AMD_CPU-NVIDIA_GPU",
    "Intel_CPU-NVIDIA_GPU", "Laptop", "VM", "Minimal/CLI",
)
KERNELS = ("linux-zen",)
FILESYSTEMS = ("ext4", "btrfs")


@dataclass
class DiskSelection:
    device: str
    stable_id: str
    role: str  # system, home, data
    data_name: str | None = None


@dataclass
class InstallPlan:
    profile: str
    disks: list[DiskSelection]
    hostname: str = "archlinux"
    username: str = "user"
    kernel: str = "linux-zen"
    filesystem: str = "ext4"
    encryption_enabled: bool = True
    timezone: str = "Europe/Kyiv"
    locales: list[str] = field(default_factory=lambda: ["en_US.UTF-8", "uk_UA.UTF-8"])
    keymaps: list[str] = field(default_factory=lambda: ["us", "ua"])
    default_keymap: str = "us"
    components: list[str] = field(default_factory=list)
    packages: list[str] = field(default_factory=list)
    aur_helper: str | None = None

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.profile not in PROFILES:
            errors.append("Unknown installation profile.")
        if self.kernel not in KERNELS:
            errors.append("Unsupported kernel.")
        if self.filesystem not in FILESYSTEMS:
            errors.append("Unsupported filesystem.")
        if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", self.hostname or ""):
            errors.append("Hostname must be a valid DNS label (letters, digits and internal hyphens).")
        if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", self.username or ""):
            errors.append("Username must be a valid lowercase Linux account name.")
        timezone_parts = (self.timezone or "").split("/")
        if not timezone_parts or any(
            part in {"", ".", ".."} or not re.fullmatch(r"[A-Za-z0-9_+.-]+", part)
            for part in timezone_parts
        ):
            errors.append("Invalid timezone.")
        if not self.locales or any(not re.fullmatch(r"[A-Za-z0-9_.@-]+", x) for x in self.locales):
            errors.append("Invalid locale list.")
        if not self.keymaps or any(not re.fullmatch(r"[A-Za-z0-9_-]+", x) for x in self.keymaps):
            errors.append("Invalid keyboard layout list.")
        if self.default_keymap not in self.keymaps:
            errors.append("Default keymap must be one of the selected layouts.")
        if self.aur_helper not in {None, "paru", "yay"}:
            errors.append("AUR helper must be paru, yay, or disabled.")
        if not self.disks or sum(d.role == "system" for d in self.disks) != 1:
            errors.append("Select exactly one system disk.")
        if sum(d.role == "home" for d in self.disks) > 1:
            errors.append("Select at most one separate home disk.")
        data_names = [d.data_name for d in self.disks if d.role == "data"]
        if len(data_names) != len(set(data_names)):
            errors.append("Data mount names must be unique.")
        seen: set[str] = set()
        seen_paths: set[str] = set()
        for disk in self.disks:
            if not disk.device.startswith("/dev/") or not disk.stable_id:
                errors.append(f"Invalid disk identity: {disk.device}.")
            if disk.device in seen_paths:
                errors.append(f"Disk selected more than once: {disk.device}.")
            seen_paths.add(disk.device)
            if disk.role not in {"system", "home", "data"}:
                errors.append(f"Invalid disk role for {disk.device}.")
            if disk.stable_id in seen:
                errors.append(f"Disk selected more than once: {disk.stable_id}.")
            seen.add(disk.stable_id)
            if disk.role == "data" and not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", disk.data_name or ""
            ):
                errors.append("Data disks need a simple mount name.")
        return errors

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = asdict(self)
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        path.chmod(0o600)

    @classmethod
    def load(cls, path: Path) -> "InstallPlan":
        raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        raw["disks"] = [DiskSelection(**item) for item in raw.get("disks", [])]
        return cls(**raw)
