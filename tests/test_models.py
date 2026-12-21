from arch_installer.models import DiskSelection, InstallPlan


def valid_plan(**overrides):
    values = {
        "profile": "Intel Desktop",
        "disks": [DiskSelection("/dev/sda", "wwn-test", "system")],
    }
    values.update(overrides)
    return InstallPlan(**values)


def test_default_plan_accepts_europe_kyiv_timezone():
    assert "Invalid timezone." not in valid_plan().validate()


def test_timezone_path_traversal_is_rejected():
    assert "Invalid timezone." in valid_plan(timezone="../etc").validate()


def test_valid_nested_timezone_is_accepted():
    assert "Invalid timezone." not in valid_plan(timezone="Europe/Kyiv").validate()
