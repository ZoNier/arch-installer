import pytest

from arch_installer.storage import StorageTarget, _mounted, _swap_belongs_to_disk, build_partition_script, partition_and_mount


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



def test_system_disk_layout_has_one_gib_efi_and_root_remainder():
    layout = build_partition_script(system=True)
    assert layout.startswith("label: gpt\n")
    assert "start=2048, size=+1G, type=U" in layout
    assert "type=L" in layout


def test_data_disk_layout_is_one_gpt_linux_partition():
    layout = build_partition_script(system=False)
    assert layout == "label: gpt\ntype=L\n"


def test_preflight_uses_swapon_show_output_mode(monkeypatch):
    from subprocess import CompletedProcess
    import arch_installer.storage as storage

    disk = {
        "path": "/dev/sda", "type": "disk", "size": 64 * 1024**3,
        "wwn": "disk-id", "serial": None, "mountpoints": [], "children": [],
    }
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        if args[0] == "swapon":
            return CompletedProcess(args, 0, "", "")
        return CompletedProcess(args, 1, "", "")

    monkeypatch.setattr(storage, "_device_tree", lambda: [disk])
    monkeypatch.setattr(storage, "run", fake_run)
    target = StorageTarget("/dev/sda", "disk-id", "system")
    assert storage.preflight([target]) == []
    swap_call = next(args for args in calls if args[0] == "swapon")
    assert "--show" in swap_call
    assert swap_call[-1] == "NAME"



def test_partition_scripts_use_real_newlines_not_literal_backslash_sequences():
    for system in (True, False):
        script = build_partition_script(system=system)
        assert "\\n" not in script
        assert script.endswith("\n")
        assert "label: gpt\n" in script



def test_preflight_rejects_read_only_disk(monkeypatch):
    from subprocess import CompletedProcess
    import arch_installer.storage as storage

    disk = {
        "path": "/dev/sda", "type": "disk", "size": 64 * 1024**3,
        "wwn": "disk-id", "serial": None, "mountpoints": [], "children": [],
        "ro": True,
    }
    monkeypatch.setattr(storage, "_device_tree", lambda: [disk])
    monkeypatch.setattr(
        storage, "run",
        lambda args, **kwargs: CompletedProcess(args, 0, "", ""),
    )
    errors = storage.preflight([StorageTarget("/dev/sda", "disk-id", "system")])
    assert any("read-only" in error for error in errors)


def test_preflight_rejects_partition_with_active_device_mapper_holder(monkeypatch, tmp_path):
    from subprocess import CompletedProcess
    import arch_installer.storage as storage

    disk = {
        "path": "/dev/sda", "name": "sda", "type": "disk",
        "size": 64 * 1024**3, "wwn": "disk-id", "serial": None,
        "mountpoints": [], "children": [
            {
                "path": "/dev/sda2", "name": "sda2", "type": "part",
                "pkname": "sda", "mountpoints": [], "children": [],
            }
        ],
    }
    holders = tmp_path / "sda2" / "holders"
    holders.mkdir(parents=True)
    (holders / "dm-0").touch()
    monkeypatch.setattr(storage, "SYS_BLOCK_PATH", tmp_path)
    monkeypatch.setattr(storage, "_device_tree", lambda: [disk])
    monkeypatch.setattr(
        storage, "run",
        lambda args, **kwargs: CompletedProcess(args, 0, "", ""),
    )
    errors = storage.preflight([StorageTarget("/dev/sda", "disk-id", "system")])
    assert any("active block-device mappings" in error for error in errors)



def test_preflight_uses_model_size_and_transport_when_disk_has_no_serial(monkeypatch):
    from subprocess import CompletedProcess
    import arch_installer.storage as storage

    disk = {
        "path": "/dev/sda", "type": "disk", "size": 64 * 1024**3,
        "model": "Test SSD", "tran": "sata", "wwn": None, "serial": None,
        "mountpoints": [], "children": [], "ro": False,
    }
    monkeypatch.setattr(storage, "_device_tree", lambda: [disk])
    monkeypatch.setattr(
        storage, "run",
        lambda args, **kwargs: CompletedProcess(args, 0, "", ""),
    )
    stable_id = "/dev/sda|Test SSD|68719476736|sata"
    assert storage.preflight([StorageTarget("/dev/sda", stable_id, "system")]) == []



def test_partitioning_stops_before_wipe_when_preflight_has_blockers(monkeypatch):
    import arch_installer.storage as storage

    calls = []
    monkeypatch.setattr(storage, "preflight", lambda *args, **kwargs: ["disk is mounted"])
    monkeypatch.setattr(storage, "run", lambda args, **kwargs: calls.append(args))
    target = StorageTarget("/dev/sda", "disk-id", "system")
    with pytest.raises(RuntimeError, match="disk is mounted"):
        storage.partition_and_mount([target], filesystem="ext4", confirmed=True)
    assert calls == []



def test_luks_format_and_open_use_stdin_for_passphrase(monkeypatch):
    import arch_installer.storage as storage

    calls = []
    monkeypatch.setattr(storage, "run", lambda args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setattr(storage.Path, "exists", lambda self: True)
    result = storage._format_and_open_luks("/dev/sda2", "cryptroot", "correct horse battery")
    assert result == "/dev/mapper/cryptroot"
    assert len(calls) == 2
    assert calls[0][0][:4] == ["cryptsetup", "luksFormat", "--type", "luks2"]
    assert calls[0][1]["input_text"] == "correct horse battery\\n"
    assert calls[1][0] == ["cryptsetup", "open", "--key-file", "-", "/dev/sda2", "cryptroot"]
    assert calls[1][1]["input_text"] == "correct horse battery\\n"
    assert all("correct horse battery" not in " ".join(args) for args, _ in calls)


def test_partition_and_mount_requires_luks_passphrase_before_preflight(monkeypatch):
    import arch_installer.storage as storage

    monkeypatch.setattr(
        storage, "preflight",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("preflight should not run")),
    )
    targets = [storage.StorageTarget("/dev/sda", "disk-1", "system")]
    with pytest.raises(ValueError, match="passphrase"):
        storage.partition_and_mount(
            targets,
            filesystem="ext4",
            confirmed=True,
            encryption_enabled=True,
            luks_passphrase="bad\\npassphrase",
        )
