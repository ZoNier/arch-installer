import pytest

from arch_installer.storage import StorageTarget, _mounted, _swap_belongs_to_disk, partition_and_mount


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



def test_swap_partition_is_mapped_to_parent_disk():
    devices = {
        "/dev/sda": {"path": "/dev/sda", "type": "disk"},
        "/dev/sda2": {"path": "/dev/sda2", "type": "part", "pkname": "sda"},
    }
    assert _swap_belongs_to_disk("/dev/sda2", "/dev/sda", devices)


def test_dm_swap_is_mapped_through_crypt_partition():
    devices = {
        "/dev/sda": {"path": "/dev/sda", "type": "disk"},
        "/dev/sda2": {"path": "/dev/sda2", "type": "part", "pkname": "sda"},
        "/dev/mapper/cryptswap": {
            "path": "/dev/mapper/cryptswap", "type": "crypt", "pkname": "sda2"
        },
    }
    assert _swap_belongs_to_disk("/dev/mapper/cryptswap", "/dev/sda", devices)
