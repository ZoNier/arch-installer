"""Repository, package availability and AUR selection helpers."""
from __future__ import annotations

import re
from pathlib import Path

from .models import InstallPlan
from .planner import load_catalog
from .runner import run


def _selected_repositories(plan: InstallPlan) -> set[str]:
    selected = set(plan.components)
    repositories: set[str] = set()
    for item in load_catalog()["components"]:
        if item["id"] in selected:
            repositories.update(item.get("repositories", []))
    return repositories


def _selected_aur_packages(plan: InstallPlan) -> list[str]:
    selected = set(plan.components)
    candidates: list[str] = []
    for item in load_catalog()["components"]:
        if item["id"] in selected and item.get("source") == "aur":
            candidates.extend(item.get("packages", []))
    if "nvidia-legacy-driver" in selected and "steam" in plan.packages:
        candidates.append("lib32-nvidia-580xx-utils")
    official = _available_official_packages(candidates)
    return [package for package in dict.fromkeys(candidates) if package not in official]


def _selected_services(plan: InstallPlan) -> list[str]:
    catalog = load_catalog()
    selected = set(plan.components)
    services: list[str] = []
    for item in catalog["components"]:
        if item["id"] in selected:
            services.extend(item.get("services", []))
    return list(dict.fromkeys(services))


def _available_official_packages(packages: list[str]) -> set[str]:
    """Resolve many official packages with one sync-database query."""
    unique = list(dict.fromkeys(packages))
    if not unique:
        return set()
    result = run(["pacman", "-Si", *unique], check=False, quiet=True)
    return set(re.findall(r"(?m)^Name\s*:\s*(\S+)\s*$", result.stdout))


def _available_groups(groups: list[str]) -> set[str]:
    available: set[str] = set()
    for group in dict.fromkeys(groups):
        result = run(["pacman", "-Sg", group], check=False, quiet=True)
        if result.returncode == 0 and result.stdout.strip():
            available.add(group)
    return available


def _repo_item_available(name: str) -> bool:
    # Keep a small single-item helper for callers and tests.
    if name in {"gnome", "base-devel"}:
        return name in _available_groups([name])
    return name in _available_official_packages([name])


def _available_optional(packages: list[str]) -> tuple[list[str], list[str]]:
    available_set = _available_official_packages(packages)
    available = [package for package in dict.fromkeys(packages) if package in available_set]
    warnings = [
        f"Optional package unavailable in enabled official repositories: {package}"
        for package in dict.fromkeys(packages) if package not in available_set
    ]
    return available, warnings


def _enable_multilib() -> None:
    config = Path("/etc/pacman.conf")
    if not config.exists():
        raise RuntimeError("/etc/pacman.conf is missing; cannot enable multilib.")
    text = config.read_text(encoding="utf-8")
    if re.search(r"(?m)^\[multilib\]\s*$", text):
        return
    match = re.search(r"(?m)^#\[multilib\]\s*\n((?:#.*\n|\s*\n)*)", text)
    if not match:
        raise RuntimeError("Could not safely locate the commented [multilib] section in pacman.conf.")
    section = match.group(0).replace("#[multilib]", "[multilib]", 1)
    section = re.sub(r"(?m)^#(Include\s*=\s*/etc/pacman.d/mirrorlist\s*)$", r"\1", section, count=1)
    if re.search(r"(?m)^\s*Include\s*=\s*/etc/pacman.d/mirrorlist", section) is None:
        raise RuntimeError("The multilib mirrorlist Include line is missing; refusing to guess.")
    config.write_text(text[:match.start()] + section + text[match.end():], encoding="utf-8")
