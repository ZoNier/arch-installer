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
