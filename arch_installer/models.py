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
class PartitionLayout:
    """One requested filesystem or preserved mount in an advanced storage layout."""

    action: str  # create, format, preserve
    mountpoint: str
    filesystem: str | None = None
    partition: str | None = None
    partition_id: str | None = None
    parent_disk: str | None = None
    size_bytes: int | None = None
    size_percent: float | None = None
    encrypted: bool = False

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.action not in {"create", "format", "preserve"}:
            errors.append(f"Invalid partition action: {self.action}.")
        valid_mountpoint = (
            self.mountpoint in {"/", "/boot", "/home", "swap"}
            or bool(re.fullmatch(r"/data/[A-Za-z0-9][A-Za-z0-9_-]{0,31}", self.mountpoint or ""))
        )
        if not valid_mountpoint:
            errors.append(f"Invalid mountpoint: {self.mountpoint}.")
        if self.filesystem is not None and self.filesystem not in {"ext4", "btrfs", "xfs", "vfat", "swap"}:
            errors.append(f"Unsupported filesystem: {self.filesystem}.")
        if self.action == "create":
            if not self.parent_disk or not self.parent_disk.startswith("/dev/"):
                errors.append("New partitions must reference a parent disk.")
            if self.partition is not None or self.partition_id is not None:
                errors.append("A new partition must not specify an existing partition identity.")
            if (self.size_bytes is None) == (self.size_percent is None):
                errors.append("New partitions need exactly one of size_bytes or size_percent.")
            if self.size_bytes is not None and self.size_bytes <= 0:
                errors.append("Partition size must be greater than zero.")
            if self.size_percent is not None and not 0 < self.size_percent <= 100:
                errors.append("Partition percentage must be greater than 0 and at most 100.")
            if self.filesystem is None:
                errors.append("New partitions must specify a filesystem.")
        else:
            if not self.partition or not self.partition.startswith("/dev/") or not self.partition_id:
                errors.append(f"{self.action.capitalize()} requires an existing partition path and stable identity.")
            if not self.parent_disk or not self.parent_disk.startswith("/dev/"):
                errors.append(f"{self.action.capitalize()} requires the parent physical disk.")
            if self.size_bytes is not None or self.size_percent is not None:
                errors.append(f"{self.action.capitalize()} must not request partition creation or resizing.")
            if self.action == "format" and self.filesystem is None:
                errors.append("Formatted partitions must specify a filesystem.")
            if self.action == "preserve" and self.filesystem is not None:
                errors.append("Preserved partitions must not request a filesystem change.")
            if self.action == "preserve" and self.encrypted:
                errors.append("Preserved partitions cannot be encrypted by the installer.")
        if self.mountpoint == "swap" and self.filesystem not in {None, "swap"}:
            errors.append("Swap mountpoint requires the swap filesystem.")
        if self.mountpoint != "swap" and self.filesystem == "swap":
            errors.append("Swap filesystem must use the swap mountpoint.")
        return errors


@dataclass
class StoragePlan:
    """Declarative storage layout, separate from the operations that apply it."""

    mode: str  # guided, advanced
    disks: list[DiskSelection] = field(default_factory=list)
    partitions: list[PartitionLayout] = field(default_factory=list)

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.mode not in {"guided", "advanced"}:
            errors.append("Storage mode must be guided or advanced.")
        disk_paths = [disk.device for disk in self.disks]
        stable_ids = [disk.stable_id for disk in self.disks]
        if len(disk_paths) != len(set(disk_paths)):
            errors.append("A physical disk is selected more than once.")
        if len(stable_ids) != len(set(stable_ids)):
            errors.append("A physical disk identity is selected more than once.")
        for disk in self.disks:
            if not disk.device.startswith("/dev/") or not disk.stable_id:
                errors.append(f"Invalid physical disk identity: {disk.device}.")
        mountpoints = [partition.mountpoint for partition in self.partitions]
        if len(mountpoints) != len(set(mountpoints)):
            errors.append("Each mountpoint can be assigned only once.")
        if self.partitions and mountpoints.count("/") != 1:
            errors.append("A configured storage layout must contain exactly one root mountpoint (/).")
        percentages: dict[str, float] = {}
        selected_disks = set(disk_paths)
        for partition in self.partitions:
            errors.extend(partition.validate())
            if partition.action == "create" and partition.parent_disk not in selected_disks:
                errors.append(f"New partition references an unselected disk: {partition.parent_disk}.")
            if partition.action in {"format", "preserve"} and partition.parent_disk not in selected_disks:
                errors.append(
                    f"Existing partition references an unselected parent disk: {partition.parent_disk}."
                )
            if partition.action == "create" and partition.size_percent is not None:
                disk = partition.parent_disk or ""
                percentages[disk] = percentages.get(disk, 0.0) + partition.size_percent
        for disk, total in percentages.items():
            if total > 100:
                errors.append(f"Partition percentages exceed 100% on {disk}.")
        if self.mode == "guided" and any(p.action != "create" for p in self.partitions):
            errors.append("Guided storage may only create new partitions.")
        return errors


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
        if self.aur_helper not in {None, "yay"}:
            errors.append("AUR helper must be yay or disabled.")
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
