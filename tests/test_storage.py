import pytest

from arch_installer.storage import StorageTarget, _mounted, partition_and_mount


def test_mountpoint_list_with_null_is_not_mounted():
    assert _mounted({"mountpoints": [None]}) == []


def test_mountpoint_detected():
    assert _mounted({"mountpoints": ["/boot", None]}) == ["/boot"]


def test_partitioning_requires_explicit_confirmation():
    target = StorageTarget("/dev/fake", "fake-id", "system")
    with pytest.raises(PermissionError):
        partition_and_mount([target], filesystem="ext4", confirmed=False)


def test_unknown_filesystem_is_rejected_before_any_disk_operation():
    target = StorageTarget("/dev/fake", "fake-id", "system")
    with pytest.raises(ValueError):
        partition_and_mount([target], filesystem="xfs", confirmed=True)
