"""Profile defaults and package dependency de-duplication."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any
from .models import InstallPlan


def load_catalog() -> dict[str, Any]:
    return json.loads((Path(__file__).parent / "catalog.json").read_text(encoding="utf-8"))


def default_components(profile: str, catalog: dict[str, Any] | None = None) -> list[str]:
    catalog = catalog or load_catalog()
    selected = []
    for item in catalog["components"]:
        if item.get("default") and profile in item.get("profiles", [
            "AMD Desktop", "Intel Desktop", "AMD_CPU-NVIDIA_GPU", "Intel_CPU-NVIDIA_GPU", "Laptop", "VM", "Minimal/CLI"
        ]):
            selected.append(item["id"])
    return list(dict.fromkeys(selected))


def resolve_packages(component_ids: list[str], catalog: dict[str, Any] | None = None) -> tuple[list[str], list[str]]:
    catalog = catalog or load_catalog()
    by_id = {item["id"]: item for item in catalog["components"]}
    packages: list[str] = []
    errors: list[str] = []
    selected = set(component_ids)
    for component_id in component_ids:
        item = by_id.get(component_id)
        if not item:
            errors.append(f"Unknown component: {component_id}")
            continue
        for dependency in item.get("dependencies", []):
            if dependency not in selected:
                errors.append(f"{item['name']} requires component: {dependency}")
        for conflict in item.get("conflicts", []):
            if conflict in selected:
                errors.append(f"{item['name']} conflicts with component: {conflict}")
        packages.extend(item.get("default_packages", item.get("packages", [])))
    return list(dict.fromkeys(packages)), errors


def build_plan(profile: str, disks, **kwargs) -> InstallPlan:
    plan = InstallPlan(profile=profile, disks=disks, components=default_components(profile), **kwargs)
    plan.packages, errors = resolve_packages(plan.components)
    if errors:
        raise ValueError("; ".join(errors))
    return plan
