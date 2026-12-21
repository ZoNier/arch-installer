from arch_installer import system


def test_plymouth_hook_is_inserted_before_block(tmp_path, monkeypatch):
    config = tmp_path / "etc" / "mkinitcpio.conf"
    config.parent.mkdir()
    config.write_text("HOOKS=(base udev autodetect microcode modconf kms keyboard keymap block filesystems fsck)\n")
    calls = []
    monkeypatch.setattr(system, "run", lambda args, **kwargs: calls.append(args))

    system._configure_plymouth("/mnt", tmp_path)

    updated = config.read_text()
    assert "keymap plymouth block" in updated
    assert len(calls) == 1
    assert calls[0] == ["arch-chroot", "/mnt", "mkinitcpio", "-P"]


def test_plymouth_hook_is_not_duplicated(tmp_path, monkeypatch):
    config = tmp_path / "etc" / "mkinitcpio.conf"
    config.parent.mkdir()
    config.write_text("HOOKS=(base udev plymouth block filesystems fsck)\n")
    monkeypatch.setattr(system, "run", lambda *args, **kwargs: None)

    system._configure_plymouth("/mnt", tmp_path)

    assert config.read_text().count("plymouth") == 1
