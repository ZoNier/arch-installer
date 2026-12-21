"""Non-destructive storage discovery and preflight validation.

This module deliberately does not partition, format, wipe, or mount devices.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from .runner import run, CommandError


@dataclass(frozen=True)
class StorageTarget:
    path: str
    stable_id: str
    role: str


def _walk(nodes):
    for node in nodes:
        yield node
        yield from _walk(node.get("children") or [])


def preflight(targets: list[StorageTarget]) -> list[str]:
    """Return blockers for the selected disks; never modify block devices."""
    errors: list[str] = []
    if not targets:
        return ["No disks selected."]
    if sum(target.role == "system" for target in targets) != 1:
        return ["Exactly one system disk must be selected."]

    try:
        raw = run([
            "lsblk", "--json", "--bytes", "-o",
            "NAME,PATH,TYPE,SIZE,WWN,SERIAL,MOUNTPOINTS",
        ]).stdout
        tree = json.loads(raw).get("blockdevices", [])
    except (CommandError, json.JSONDecodeError) as exc:
        return [f"Cannot inspect block devices: {exc}"]

    devices = {node.get("path"): node for node in _walk(tree) if node.get("path")}
    seen_ids: set[str] = set()
    seen_paths: set[str] = set()
    for target in targets:
        if target.path in seen_paths or target.stable_id in seen_ids:
            errors.append(f"Duplicate disk selection: {target.path}")
            continue
        seen_paths.add(target.path)
        seen_ids.add(target.stable_id)
        node = devices.get(target.path)
        if not node or node.get("type") != "disk":
            errors.append(f"{target.path} is not a detected whole disk.")
            continue
        actual_id = node.get("wwn") or node.get("serial") or target.path
        if actual_id != target.stable_id:
            errors.append(f"Stable identity changed for {target.path}; refresh disk inventory.")
            continue
        descendants = list(_walk(node.get("children") or []))
        mounted = [
            child.get("path") for child in [node, *descendants]
            if any(child.get("mountpoints") or [])
        ]
        if mounted:
            errors.append(f"{target.path} has mounted filesystems: {', '.join(mounted)}")

    try:
        active_swap = run(["swapon", "--noheadings", "--raw", "--output", "NAME"]).stdout.split()
    except CommandError:
        active_swap = []
    for target in targets:
        if any(swap == target.path or swap.startswith(target.path) for swap in active_swap):
            errors.append(f"{target.path} contains active swap; disable it before installation.")
    return errors
