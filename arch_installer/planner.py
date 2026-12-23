"""Profile defaults and package dependency de-duplication."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import PROFILES, InstallPlan


def load_catalog() -> dict[str, Any]:
    """Load the compact catalog and expand shared metadata for consumers."""
    raw = json.loads(
        (Path(__file__).parent / "catalog.json").read_text(encoding="utf-8")
    )
    component_defaults = raw.get("component_defaults", {})
    source_defaults = raw.get("source_defaults", {})
    profile_sets = raw.get("profile_sets", {})
    components = []

    for source_item in raw.get("components", []):
        item = dict(component_defaults)
        source = source_item.get("source", "official")
        item.update(source_defaults.get(source, {}))
        item.update(source_item)

        profile_set = item.pop("profile_set", None)
        if profile_set is not None:
            try:
                item["profiles"] = list(profile_sets[profile_set])
            except KeyError as exc:
                raise ValueError(
                    f"Unknown profile set '{profile_set}' in component '{item.get('id', '?')}'."
                ) from exc

        components.append(item)

    ids = [item.get("id") for item in components]
    if len(ids) != len(set(ids)):
        raise ValueError("Catalog contains duplicate component IDs.")

    categories = list(dict.fromkeys(
        item.get("category", "Other") for item in components
    ))
    raw["components"] = components
    raw["categories"] = categories
    return raw


def default_components(profile: str, catalog: dict[str, Any] | None = None) -> list[str]:
    catalog = catalog or load_catalog()
    selected = []
    for item in catalog["components"]:
        if item.get("default") and profile in item.get("profiles", PROFILES):
            selected.append(item["id"])
    return list(dict.fromkeys(selected))


def resolve_packages(
    component_ids: list[str],
    catalog: dict[str, Any] | None = None,
) -> tuple[list[str], list[str]]:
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
    catalog = load_catalog()
    plan = InstallPlan(
        profile=profile,
        disks=disks,
        components=default_components(profile, catalog),
        **kwargs,
    )
    plan.packages, errors = resolve_packages(plan.components, catalog)
    if errors:
        raise ValueError("; ".join(errors))
    return plan
