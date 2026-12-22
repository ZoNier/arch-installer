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



def test_install_plan_defaults_to_luks2_and_linux_zen():
    plan = valid_plan()
    assert plan.kernel == "linux-zen"
    assert plan.encryption_enabled is True
    assert not plan.validate()


def test_install_plan_can_disable_disk_encryption():
    plan = valid_plan(encryption_enabled=False)
    assert not plan.validate()
