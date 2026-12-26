"""Disk discovery, safety checks, partitioning and mounting.

All destructive operations are confined to partition_and_mount(), which must only
be called after the UI's single explicit erase confirmation.
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .runner import run, CommandError

SYS_BLOCK_PATH = Path("/sys/class/block")


@dataclass(frozen=True)
class StorageTarget:
    path: str
    stable_id: str
    role: str
    data_name: str | None = None


def _walk(nodes):
    for node in nodes:
        yield node
        yield from _walk(node.get("children") or [])


def _mounted(node: dict) -> list[str]:
    result = []
    for point in node.get("mountpoints") or []:
        if isinstance(point, str) and point:
            result.append(point)
    return result


def _holders(node: dict) -> list[str]:
    name = node.get("name")
    if not name:
        return []
    directory = SYS_BLOCK_PATH / name / "holders"
    try:
        return sorted(item.name for item in directory.iterdir())
    except FileNotFoundError:
        return []


def _device_tree() -> list[dict]:
    raw = run([
        "lsblk", "--json", "--bytes", "-o",
        "NAME,PATH,TYPE,SIZE,MODEL,TRAN,WWN,SERIAL,MOUNTPOINTS,PKNAME,PARTN,PARTTYPE,RO",
    ]).stdout
    return json.loads(raw).get("blockdevices", [])


def _swap_belongs_to_disk(swap_path: str, disk_path: str, devices: dict[str, dict]) -> bool:
    node = devices.get(swap_path)
    visited: set[str] = set()
    while node:
        path = node.get("path")
        if path == disk_path:
            return True
        if not path or path in visited:
            return False
        visited.add(path)
        parent = node.get("pkname")
        if not parent:
            return False
        parent_path = parent if parent.startswith("/dev/") else f"/dev/{parent}"
        node = devices.get(parent_path)
    # Fallback for direct partition paths when lsblk omitted parent metadata.
    return swap_path == disk_path or swap_path.startswith(disk_path + "p") or (
        swap_path.startswith(disk_path) and swap_path[len(disk_path):len(disk_path) + 1].isdigit()
    )


def preflight(targets: list[StorageTarget], *, min_system_bytes: int = 8 * 1024**3) -> list[str]:
    """Return blockers without modifying any block device."""
    errors: list[str] = []
    if not targets:
        return ["No disks selected."]
    if sum(target.role == "system" for target in targets) != 1:
        return ["Exactly one system disk must be selected."]

    try:
        tree = _device_tree()
    except (CommandError, json.JSONDecodeError) as exc:
        return [f"Cannot inspect block devices: {exc}"]

    devices = {node.get("path"): node for node in _walk(tree) if node.get("path")}
    if sum(target.role == "home" for target in targets) > 1:
        errors.append("Only one separate home disk can be selected.")
    data_names = [target.data_name for target in targets if target.role == "data"]
    if len(data_names) != len(set(data_names)):
        errors.append("Data disk mount names must be unique.")
    seen_ids: set[str] = set()
    seen_paths: set[str] = set()
    for target in targets:
        if target.role not in {"system", "home", "data"}:
            errors.append(f"Invalid disk role for {target.path}.")
            continue
        if target.path in seen_paths or target.stable_id in seen_ids:
            errors.append(f"Duplicate disk selection: {target.path}")
            continue
        seen_paths.add(target.path)
        seen_ids.add(target.stable_id)
        if not target.path.startswith("/dev/"):
            errors.append(f"Invalid device path: {target.path}")
            continue
        node = devices.get(target.path)
        if not node or node.get("type") != "disk":
            errors.append(f"{target.path} is not a detected whole disk.")
            continue
        minimum_size = min_system_bytes if target.role == "system" else 1024**3
        if int(node.get("size") or 0) < minimum_size:
            errors.append(f"{target.path} is too small for the {target.role} layout.")
        if bool(node.get("ro")):
            errors.append(f"{target.path} is read-only and cannot be partitioned.")
        actual_id = node.get("wwn") or node.get("serial") or (
            f"{target.path}|{(node.get('model') or '').strip()}|{int(node.get('size') or 0)}|{node.get('tran') or ''}"
        )
        if actual_id != target.stable_id:
            errors.append(f"Stable identity changed for {target.path}; refresh disk inventory.")
            continue
        mounted = []
        busy_holders = []
        for child in [node, *_walk(node.get("children") or [])]:
            mounted.extend(_mounted(child))
            holders = _holders(child)
            if holders:
                busy_holders.append(f"{child.get('path')}: {', '.join(holders)}")
        if mounted:
            errors.append(f"{target.path} has mounted filesystems: {', '.join(sorted(set(mounted)))}")
        if busy_holders:
            errors.append(
                f"{target.path} is in use by active block-device mappings: "
                + "; ".join(busy_holders)
            )
        if target.role == "data" and (
            not target.data_name or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}", target.data_name)
        ):
            errors.append(f"Invalid data mount name for {target.path}.")

    try:
        active_swap = run(["swapon", "--show", "--noheadings", "--raw", "--output", "NAME"]).stdout.split()
    except CommandError as exc:
        errors.append(f"Cannot inspect active swap: {exc}")
        active_swap = []
    for target in targets:
        if any(_swap_belongs_to_disk(swap, target.path, devices) for swap in active_swap):
            errors.append(f"{target.path} contains active swap; disable it before installation.")
    return errors


def _partition_paths(disk: str, *, system: bool) -> tuple[str, str | None]:
    """Discover and validate the exact GPT partitions created on a disk."""
    efi_type = "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
    linux_type = "0fc63daf-8483-4772-8e79-3d69d8477de4"
    for node in _device_tree():
        if node.get("path") != disk or node.get("type") != "disk":
            continue
        children = {
            int(child.get("partn") or 0): child
            for child in (node.get("children") or [])
            if child.get("partn") is not None
        }
        first = children.get(1)
        second = children.get(2)
        if not first or not first.get("path"):
            break
        if (first.get("parttype") or "").lower() != (efi_type if system else linux_type):
            raise RuntimeError(f"Unexpected partition type on {disk} partition 1.")
        if not system:
            return first["path"], None
        if not second or not second.get("path"):
            raise RuntimeError(f"Could not discover root partition created on {disk}.")
        if (second.get("parttype") or "").lower() != linux_type:
            raise RuntimeError(f"Unexpected partition type on {disk} partition 2.")
        return first["path"], second["path"]
    raise RuntimeError(f"Could not discover the expected partition layout created on {disk}.")


def build_partition_script(*, system: bool) -> str:
    """Return a deterministic GPT layout for unit tests and sfdisk."""
    if system:
        return (
            "label: gpt\n"
            "unit: sectors\n\n"
            "start=2048, size=+1G, type=U\n"
            "type=L\n"
        )
    return "label: gpt\ntype=L\n"


def _partition(disk: str, *, system: bool) -> tuple[str, str | None]:
    # Wipe signatures and partition tables only on explicitly selected disks.
    run(["wipefs", "--all", "--force", disk])
    run(
        ["sfdisk", "--wipe", "always", "--wipe-partitions", "always", disk],
        input_text=build_partition_script(system=system),
    )
    if shutil.which("partprobe"):
        run(["partprobe", disk])
    else:
        run(["blockdev", "--rereadpt", disk])
    run(["udevadm", "settle"])
    return _partition_paths(disk, system=system)
def _format_and_open_luks(partition: str, mapper_name: str, passphrase: str) -> str:
    """Format a partition as LUKS2 and open its mapper without exposing the key in argv."""
    if not passphrase or any(char in passphrase for char in ("\n", "\r", "\0")):
        raise ValueError("A valid non-empty LUKS passphrase is required.")
    # With --key-file -, stdin is consumed as raw key bytes. Do not append
    # a newline: it would become part of the LUKS key and make the normal
    # interactive boot prompt reject the user's actual passphrase.
    run(
        ["cryptsetup", "luksFormat", "--type", "luks2", "--batch-mode", "--key-file", "-", partition],
        input_text=passphrase,
    )
    run(
        ["cryptsetup", "open", "--key-file", "-", partition, mapper_name],
        input_text=passphrase,
    )
    mapper_path = f"/dev/mapper/{mapper_name}"
    if not Path(mapper_path).exists():
        raise RuntimeError(f"LUKS mapper was not created: {mapper_path}")
    return mapper_path


def partition_and_mount(
    targets: list[StorageTarget],
    *,
    filesystem: str,
    confirmed: bool = False,
    mount_root: str = "/mnt",
    min_system_bytes: int = 8 * 1024**3,
    encryption_enabled: bool = False,
    luks_passphrase: str | None = None,
) -> dict[str, str]:
    """Destructively partition selected disks and mount the target layout.

    The caller is responsible for obtaining the one explicit user confirmation.
    This function re-runs preflight immediately before the first destructive call.
    """
    if not confirmed:
        raise PermissionError("Explicit erase confirmation is required.")
    if filesystem not in {"ext4", "btrfs"}:
        raise ValueError("Filesystem must be ext4 or btrfs.")
    if encryption_enabled and (
        not luks_passphrase
        or any(char in luks_passphrase for char in ("\n", "\r", "\0"))
    ):
        raise ValueError("A valid LUKS2 passphrase is required before disk partitioning.")
    if not encryption_enabled and luks_passphrase is not None:
        raise ValueError("A LUKS passphrase was provided while encryption is disabled.")
    blockers = preflight(targets, min_system_bytes=min_system_bytes)
    if blockers:
        raise RuntimeError("Storage preflight failed: " + "; ".join(blockers))

    system = next(target for target in targets if target.role == "system")
    efi_part, root_part = _partition(system.path, system=True)
    if root_part is None:
        raise RuntimeError("System disk partitioning did not create both EFI and root partitions.")

    root_device = (
        _format_and_open_luks(root_part, "cryptroot", str(luks_passphrase))
        if encryption_enabled else root_part
    )
    if filesystem == "ext4":
        run(["mkfs.ext4", "-F", root_device])
        root_fstype = "ext4"
    else:
        run(["mkfs.btrfs", "-f", root_device])
        root_fstype = "btrfs"

    # Remove any stale filesystem signatures from the newly-created ESP and
    # verify the FAT filesystem before mounting it. Explicit -t avoids
    # ambiguous kernel filesystem probing on reused partition devices.
    run(["wipefs", "--all", "--force", efi_part])
    run(["mkfs.fat", "-F", "32", efi_part])
    efi_fstype = run(["blkid", "-s", "TYPE", "-o", "value", efi_part]).stdout.strip()
    if efi_fstype != "vfat":
        raise RuntimeError(
            f"EFI partition {efi_part} has unexpected filesystem type "
            f"{efi_fstype or 'unknown'} after formatting; expected vfat."
        )

    run(["mount", "-t", root_fstype, root_device, mount_root])
    boot = str(PurePosixPath(mount_root) / "boot")
    run(["mkdir", "-p", boot])
    run(["mount", "-t", "vfat", efi_part, boot])
    mounts = {"root": root_device, "boot": efi_part}
    if encryption_enabled:
        mounts["root_luks"] = root_part

    for target in targets:
        if target.role == "system":
            continue
        part, _ = _partition(target.path, system=False)
        data_device = part
        if encryption_enabled and target.role == "home":
            data_device = _format_and_open_luks(part, "crypthome", str(luks_passphrase))
            mounts["home_luks"] = part
        if filesystem == "ext4":
            run(["mkfs.ext4", "-F", data_device])
        else:
            run(["mkfs.btrfs", "-f", data_device])
        if target.role == "home":
            destination = str(PurePosixPath(mount_root) / "home")
            key = "home"
        else:
            destination = str(PurePosixPath(mount_root) / "data" / str(target.data_name))
            key = f"data:{target.data_name}"
        run(["mkdir", "-p", destination])
        run(["mount", data_device, destination])
        mounts[key] = data_device
    return mounts
