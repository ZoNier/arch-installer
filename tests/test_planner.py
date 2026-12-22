from arch_installer.models import DiskSelection, InstallPlan
from arch_installer.planner import default_components, resolve_packages


def test_profile_defaults_include_base_tools_and_fonts():
    selected = default_components("Intel Desktop")
    assert "base-tools" in selected
    assert "fonts-base" in selected


def test_virtualization_frontends_are_mutually_exclusive():
    _, errors = resolve_packages(["vm-boxes", "vm-manager"])
    assert errors


def test_plan_requires_exactly_one_system_disk():
    plan = InstallPlan(profile="VM", disks=[
        DiskSelection("/dev/sda", "wwn-a", "system"),
        DiskSelection("/dev/sdb", "wwn-b", "system"),
    ])
    assert any("exactly one system disk" in e for e in plan.validate())


def test_data_mount_name_is_validated():
    plan = InstallPlan(profile="VM", disks=[
        DiskSelection("/dev/sda", "wwn-a", "system"),
        DiskSelection("/dev/sdb", "wwn-b", "data", "../etc"),
    ])
    assert any("mount name" in e for e in plan.validate())



def test_desktop_defaults_include_user_themes_and_sublime_text():
    selected = set(default_components("Laptop"))
    assert {
        "papirus-icons", "qogir-cursor", "sublime-text",
        "adw-gtk-theme", "gnome-connections", "gnome-disk-utility",
    }.issubset(selected)


def test_minimal_profile_excludes_desktop_appearance_and_app_defaults():
    selected = set(default_components("Minimal/CLI"))
    assert "papirus-icons" not in selected
    assert "qogir-cursor" not in selected
    assert "sublime-text" not in selected
    assert "gnome-connections" not in selected
