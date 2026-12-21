from arch_installer.models import DiskSelection, InstallPlan
from arch_installer.planner import default_components, load_catalog, resolve_packages
from arch_installer.system import _selected_aur_packages


def test_catalog_splits_desktop_apps_and_font_categories():
    catalog = load_catalog()
    ids = {item["id"] for item in catalog["components"]}
    assert "desktop-apps" not in ids
    assert {"firefox", "steam", "telegram", "fonts-cjk", "fonts-nerd"} <= ids


def test_firefox_is_default_only_for_desktop_profiles():
    assert "firefox" in default_components("Intel Desktop")
    assert "firefox" in default_components("Laptop")
    assert "firefox" not in default_components("Minimal/CLI")
    assert "steam" not in default_components("Intel Desktop")


def test_only_explicitly_selected_aur_components_resolve_to_aur(monkeypatch):
    from arch_installer import system
    monkeypatch.setattr(system, "_available_official_packages", lambda packages: set())
    plan = InstallPlan(
        profile="Intel Desktop",
        disks=[DiskSelection("/dev/sda", "id-a", "system")],
        components=["fonts-mono", "fonts-base"],
        aur_helper="paru",
    )
    assert _selected_aur_packages(plan) == ["ttf-input"]


def test_multiple_virtualization_frontends_are_rejected():
    _, errors = resolve_packages(["vm-boxes", "vm-cockpit"])
    assert errors



def test_legacy_nvidia_driver_and_steam_lib32_are_explicit_aur_packages(monkeypatch):
    from arch_installer import system

    monkeypatch.setattr(system, "_available_official_packages", lambda packages: set())
    plan = InstallPlan(
        profile="Intel Desktop",
        disks=[DiskSelection("/dev/sda", "id-a", "system")],
        components=["nvidia-legacy-driver"],
        packages=["steam"],
        aur_helper="paru",
    )
    assert _selected_aur_packages(plan) == [
        "nvidia-580xx-dkms",
        "nvidia-580xx-utils",
        "lib32-nvidia-580xx-utils",
    ]
