from arch_installer import system


def test_nvidia_modules_are_added_to_mkinitcpio(tmp_path, monkeypatch):
    config = tmp_path / "etc" / "mkinitcpio.conf"
    config.parent.mkdir()
    config.write_text("MODULES=()\nHOOKS=(base udev autodetect kms modconf block filesystems fsck)\n")
    calls = []
    monkeypatch.setattr(system, "run", lambda args, **kwargs: calls.append(args))

    system._configure_nvidia_initramfs(
        "/mnt", tmp_path, "Intel Corporation UHD Graphics; NVIDIA Corporation RTX 4070"
    )

    updated = config.read_text()
    assert "MODULES=(nvidia nvidia_modeset nvidia_uvm nvidia_drm i915)" in updated
    assert "kms" not in updated
    assert calls == [["arch-chroot", "/mnt", "mkinitcpio", "-P"]]


def test_nvidia_modules_are_not_duplicated(tmp_path, monkeypatch):
    config = tmp_path / "etc" / "mkinitcpio.conf"
    config.parent.mkdir()
    config.write_text("MODULES=(nvidia nvidia_modeset nvidia_uvm nvidia_drm)\nHOOKS=(base udev kms block filesystems fsck)\n")
    monkeypatch.setattr(system, "run", lambda *args, **kwargs: None)

    system._configure_nvidia_initramfs("/mnt", tmp_path, "NVIDIA Corporation RTX 4070")

    assert config.read_text().count("nvidia_drm") == 1
