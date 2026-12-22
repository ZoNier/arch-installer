from arch_installer.system import _gpu_packages, _microcode


def test_microcode_is_selected_from_cpu_vendor():
    assert _microcode({"cpu_vendor": "AMD"}) == ["amd-ucode"]
    assert _microcode({"cpu_vendor": "Intel"}) == ["intel-ucode"]
    assert _microcode({"cpu_vendor": "Unknown"}) == []


def test_gpu_drivers_are_detected_independently_of_cpu():
    assert _gpu_packages({"cpu_vendor": "Intel", "gpus": ["AMD Radeon Graphics"]}) == [
        "mesa", "vulkan-radeon"
    ]
    assert _gpu_packages({"cpu_vendor": "AMD", "gpus": ["NVIDIA Corporation GA102 [GeForce RTX 3080]"]}) == [
        "nvidia-open", "nvidia-utils"
    ]
    assert _gpu_packages({"cpu_vendor": "Intel", "gpus": ["Intel UHD Graphics"]}) == [
        "mesa", "vulkan-intel"
    ]


def test_nvidia_driver_tracks_selected_kernel():
    from arch_installer.system import _gpu_packages

    hw = {"gpus": ["NVIDIA Corporation AD104 [GeForce RTX 4070]"]}
    assert _gpu_packages(hw, "linux-lts") == ["nvidia-open-lts", "nvidia-utils"]
    assert _gpu_packages(hw, "linux-zen") == ["nvidia-open-dkms", "nvidia-utils"]


def test_legacy_nvidia_is_not_given_an_incompatible_open_driver():
    from arch_installer.system import _gpu_packages, _gpu_warnings

    hw = {"gpus": ["NVIDIA Corporation GP104 [GeForce GTX 1080]"]}
    assert _gpu_packages(hw) == ["mesa"]
    assert _gpu_warnings(hw)



def test_legacy_nvidia_steam_uses_aur_lib32_package():
    from arch_installer.system import _steam_32bit_packages

    hw = {"gpus": ["NVIDIA Corporation GP104 [GeForce GTX 1080]"]}
    assert _steam_32bit_packages(hw, legacy_nvidia=True) == []


def test_hybrid_nvidia_gets_prime_offload_utility():
    from arch_installer.system import _gpu_packages

    hw = {
        "gpus": [
            "Intel Corporation UHD Graphics",
            "NVIDIA Corporation AD104 [GeForce RTX 4070]",
        ]
    }
    assert "nvidia-prime" in _gpu_packages(hw, "linux")



def test_explicit_legacy_driver_does_not_mix_open_nvidia_packages():
    from arch_installer.system import _gpu_packages

    hw = {
        "gpus": [
            "Intel Corporation UHD Graphics",
            "NVIDIA Corporation AD104 [GeForce RTX 4070]",
        ]
    }
    packages = _gpu_packages(hw, "linux", legacy_nvidia=True)
    assert "vulkan-intel" in packages
    assert "nvidia-open" not in packages
    assert "nvidia-utils" not in packages
    assert "nvidia-prime" not in packages


def test_zram_is_configured_as_compressed_swap(tmp_path):
    from arch_installer.system import BASE_PACKAGES, _configure_zram

    _configure_zram(tmp_path)
    config = (tmp_path / "etc/systemd/zram-generator.conf").read_text()
    assert "zram-generator" in BASE_PACKAGES
    assert "[zram0]" in config
    assert "zram-size = min(ram / 2, 8192)" in config
    assert "compression-algorithm = zstd" in config
    assert config.splitlines() == [
        "[zram0]",
        "zram-size = min(ram / 2, 8192)",
        "compression-algorithm = zstd",
    ]


def test_repository_group_is_checked_before_package(monkeypatch):
    from subprocess import CompletedProcess
    import arch_installer.system as system

    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return CompletedProcess(args, 0 if args[1] == "-Sg" else 1, "gnome package-a\n" if args[1] == "-Sg" else "", "")

    monkeypatch.setattr(system, "run", fake_run)
    assert system._repo_item_available("gnome")
    assert calls == [["pacman", "-Sg", "gnome"]]



def test_pacman_metadata_is_parsed_for_multiple_packages(monkeypatch):
    from subprocess import CompletedProcess
    import arch_installer.system as system

    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return CompletedProcess(
            args, 1,
            "Repository : extra\nName : firefox\n\nRepository : extra\nName : gnome-shell\n",
            "error: package 'missing-package' was not found",
        )

    monkeypatch.setattr(system, "run", fake_run)
    assert system._available_official_packages(
        ["firefox", "gnome-shell", "missing-package"]
    ) == {"firefox", "gnome-shell"}
    assert len(calls) == 1
    assert calls[0][:2] == ["pacman", "-Si"]



def test_secure_boot_state_is_read_from_efi_variable(tmp_path, monkeypatch):
    import arch_installer.system as system

    efivars = tmp_path / "efivars"
    efivars.mkdir()
    variable = efivars / "SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"
    monkeypatch.setattr(system, "Path", lambda value: efivars if value == "/sys/firmware/efi/efivars" else __import__("pathlib").Path(value))
    variable.write_bytes(b"\x07\x00\x00\x00\x01")
    assert system._secure_boot_enabled()


def test_secure_boot_absent_or_disabled_is_not_blocking(tmp_path, monkeypatch):
    import arch_installer.system as system
    from pathlib import Path as RealPath

    efivars = tmp_path / "efivars"
    efivars.mkdir()
    monkeypatch.setattr(system, "Path", lambda value: efivars if value == "/sys/firmware/efi/efivars" else RealPath(value))
    assert not system._secure_boot_enabled()
    variable = efivars / "SecureBoot-test"
    variable.write_bytes(b"\x07\x00\x00\x00\x00")
    assert not system._secure_boot_enabled()



def test_mount_preflight_detects_stale_nested_mountpoints():
    from arch_installer.system import _mounts_below

    assert _mounts_below("/mnt", ["/", "/boot", "/mnt/boot", "/mnt/data/x"]) == [
        "/mnt/boot", "/mnt/data/x"
    ]
    assert _mounts_below("/mnt", ["/", "/boot", "/home"]) == []



def test_intel_laptop_firmware_does_not_pull_amd_or_nvidia_packages():
    from arch_installer.system import _firmware_packages

    packages = _firmware_packages({
        "cpu_vendor": "Intel",
        "gpus": ["Intel Corporation UHD Graphics"],
        "network_controllers": ["Realtek Semiconductor Co., Ltd. RTL8852AE"],
    })
    assert "linux-firmware-intel" in packages
    assert "linux-firmware-realtek" in packages
    assert "linux-firmware-other" in packages
    assert "linux-firmware-whence" in packages
    assert "linux-firmware-amd" not in packages
    assert "linux-firmware-amdgpu" not in packages
    assert "linux-firmware-radeon" not in packages
    assert "linux-firmware-nvidia" not in packages


def test_firmware_selection_follows_detected_amd_cpu_and_nvidia_gpu():
    from arch_installer.system import _firmware_packages

    packages = _firmware_packages({
        "cpu_vendor": "AMD",
        "gpus": ["NVIDIA Corporation AD104 [GeForce RTX 4070]"],
        "network_controllers": ["Qualcomm Atheros Wi-Fi"],
    })
    assert "linux-firmware-amd" in packages
    assert "linux-firmware-nvidia" in packages
    assert "linux-firmware-atheros" in packages
    assert "linux-firmware-intel" not in packages
    assert "linux-firmware-amdgpu" not in packages


def test_pacstrap_stages_separate_base_kernel_desktop_and_apps():
    from arch_installer.models import DiskSelection, InstallPlan
    from arch_installer.system import _pacstrap_stages

    plan = InstallPlan(
        profile="Laptop",
        disks=[DiskSelection("/dev/sda", "disk-1", "system")],
        packages=["firefox"],
    )
    stages = _pacstrap_stages(
        plan,
        {"cpu_vendor": "Intel", "gpus": ["Intel UHD Graphics"]},
        ["firefox"],
        [],
    )
    names = [name for name, _ in stages]
    assert names == [
        "Base system",
        "Kernel, firmware and hardware drivers",
        "GNOME desktop and audio",
        "Selected applications and tools",
    ]
    assert "linux-firmware" not in stages[0][1]
    assert "linux-firmware-intel" in stages[1][1]
    assert "linux-firmware-nvidia" not in stages[1][1]
    assert "gnome" in stages[2][1]
    assert "firefox" in stages[3][1]


def test_minimal_pacstrap_stages_do_not_include_gnome():
    from arch_installer.models import DiskSelection, InstallPlan
    from arch_installer.system import _pacstrap_stages

    plan = InstallPlan(
        profile="Minimal/CLI",
        disks=[DiskSelection("/dev/sda", "disk-1", "system")],
    )
    stages = _pacstrap_stages(
        plan, {"cpu_vendor": "Unknown", "gpus": []}, [], []
    )
    assert [name for name, _ in stages] == [
        "Base system", "Kernel, firmware and hardware drivers"
    ]



def test_keyboard_configuration_writes_target_files_without_localectl(tmp_path):
    from arch_installer.models import DiskSelection, InstallPlan
    from arch_installer.system import _configure_keyboard

    plan = InstallPlan(
        profile="Laptop",
        disks=[DiskSelection("/dev/sda", "disk-1", "system")],
        keymaps=["us", "ua"],
        default_keymap="us",
    )
    _configure_keyboard(tmp_path, plan)
    vconsole = (tmp_path / "etc/vconsole.conf").read_text()
    xorg = (tmp_path / "etc/X11/xorg.conf.d/00-keyboard.conf").read_text()
    assert vconsole == "KEYMAP=us\n"
    assert 'Option "XkbLayout" "us,ua"' in xorg
    assert 'Option "XkbOptions" "grp:win_space_toggle"' in xorg
    assert "\\n" not in xorg



def test_intel_firmware_is_selected_from_detected_intel_devices_not_cpu_alone():
    from arch_installer.system import _firmware_packages

    packages = _firmware_packages({
        "cpu_vendor": "Intel",
        "gpus": [],
        "network_controllers": ["Intel Corporation Wi-Fi 6 AX201"],
    })
    assert "linux-firmware-intel" in packages
    assert "linux-firmware-amdgpu" not in packages
    assert "linux-firmware-nvidia" not in packages



def test_linux_zen_is_the_only_supported_kernel():
    from arch_installer.models import KERNELS, InstallPlan, DiskSelection
    from arch_installer.system import KERNEL_PACKAGES

    assert KERNELS == ("linux-zen",)
    assert set(KERNEL_PACKAGES) == {"linux-zen"}
    plan = InstallPlan(
        profile="Intel Desktop",
        disks=[DiskSelection("/dev/sda", "disk-1", "system")],
    )
    assert plan.kernel == "linux-zen"
    assert not plan.validate()


def test_desktop_packages_include_filesystem_tools_and_plymouth():
    from arch_installer.system import DESKTOP_PACKAGES

    expected = {
        "plymouth", "ntfs-3g", "ntfsprogs",
        "xfsprogs", "btrfs-progs", "f2fs-tools", "udftools",
        "dosfstools", "exfatprogs",
    }
    assert expected.issubset(set(DESKTOP_PACKAGES))


def test_minimal_profile_does_not_get_desktop_filesystem_tools_or_plymouth():
    from arch_installer.models import DiskSelection, InstallPlan
    from arch_installer.system import _pacstrap_stages

    plan = InstallPlan(
        profile="Minimal/CLI",
        disks=[DiskSelection("/dev/sda", "disk-1", "system")],
    )
    stages = _pacstrap_stages(plan, {"cpu_vendor": "Unknown", "gpus": []}, [], [])
    installed = {package for _, packages in stages for package in packages}
    assert "plymouth" not in installed
    assert "ntfs-3g" not in installed
    assert "gnome-disk-utility" not in installed


def test_encryption_adds_cryptsetup_to_kernel_stage():
    from arch_installer.models import DiskSelection, InstallPlan
    from arch_installer.system import _pacstrap_stages

    plan = InstallPlan(
        profile="Laptop",
        disks=[DiskSelection("/dev/sda", "disk-1", "system")],
        encryption_enabled=True,
    )
    stages = _pacstrap_stages(plan, {"cpu_vendor": "Intel", "gpus": []}, [], [])
    kernel_stage = dict(stages)["Kernel, firmware and hardware drivers"]
    assert "cryptsetup" in kernel_stage


def test_appearance_defaults_select_installed_themes(tmp_path, monkeypatch):
    import arch_installer.system as system

    icons = tmp_path / "usr/share/icons"
    themes = tmp_path / "usr/share/themes"
    (icons / "Papirus-Dark").mkdir(parents=True)
    (icons / "Qogir").mkdir()
    (icons / "Qogir/cursors").mkdir()
    (themes / "adw-gtk3-dark").mkdir(parents=True)
    calls = []
    monkeypatch.setattr(system, "run", lambda args, **kwargs: calls.append(args))
    system._configure_desktop_appearance(tmp_path, "/mnt")

    dconf = (tmp_path / "etc/dconf/db/local.d/00-appearance").read_text()
    gtk = (tmp_path / "etc/gtk-3.0/settings.ini").read_text()
    assert "color-scheme='prefer-dark'" in dconf
    assert "gtk-theme='adw-gtk3-dark'" in dconf
    assert "icon-theme='Papirus-Dark'" in dconf
    assert "cursor-theme='Qogir'" in dconf
    assert "gtk-application-prefer-dark-theme=1" in gtk
    assert calls == [["arch-chroot", "/mnt", "dconf", "update"]]


def test_luks_initramfs_configures_sd_encrypt_and_home_crypttab(tmp_path, monkeypatch):
    import arch_installer.system as system

    config = tmp_path / "etc/mkinitcpio.conf"
    config.parent.mkdir(parents=True)
    config.write_text("MODULES=()\nHOOKS=(base systemd autodetect modconf kms keyboard sd-vconsole block filesystems fsck)\n")
    monkeypatch.setattr(system, "_luks_uuid", lambda mapper: {
        "cryptroot": "11111111-1111-1111-1111-111111111111",
        "crypthome": "22222222-2222-2222-2222-222222222222",
    }[mapper])
    calls = []
    monkeypatch.setattr(system, "run", lambda args, **kwargs: calls.append(args))
    root_uuid = system._configure_luks_initramfs("/mnt", tmp_path, separate_home=True)

    hooks = config.read_text()
    assert "sd-encrypt" in hooks
    assert hooks.index("block") < hooks.index("sd-encrypt") < hooks.index("filesystems")
    crypttab = (tmp_path / "etc/crypttab").read_text()
    assert "crypthome UUID=22222222-2222-2222-2222-222222222222 none luks,x-initrd.attach" in crypttab
    assert root_uuid == "11111111-1111-1111-1111-111111111111"
    assert calls == [["arch-chroot", "/mnt", "mkinitcpio", "-P"]]



def test_aur_helper_build_is_noninteractive_and_installed_by_root(tmp_path, monkeypatch):
    import arch_installer.system as system

    (tmp_path / "etc/sudoers.d").mkdir(parents=True)
    calls = []
    sudoers_seen = []

    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        if args[:3] == ["arch-chroot", str(tmp_path), "visudo"]:
            sudoers_path = tmp_path / "etc/sudoers.d/99-arch-installer-aur"
            if sudoers_path.exists():
                sudoers_seen.append(sudoers_path.read_text())
        if args[:3] == ["arch-chroot", str(tmp_path), "install"]:
            (tmp_path / "tmp/arch-installer-aur").mkdir(parents=True, exist_ok=True)
        if args[-1].endswith("/build_helper.py"):
            package_dir = tmp_path / "tmp/arch-installer-aur/yay"
            package_dir.mkdir(parents=True, exist_ok=True)
            (package_dir / "yay-13.0.0-1-x86_64.pkg.tar.zst").write_bytes(b"package")
        return __import__("subprocess").CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(system, "run", fake_run)
    warnings = system._install_aur_packages(
        str(tmp_path), "installer", "yay", ["sublime-text-4"]
    )
    assert warnings == []
    assert len(sudoers_seen) == 1
    assert "Defaults:installer !authenticate" in sudoers_seen[0]
    assert "installer ALL=(root) NOPASSWD: /usr/bin/pacman" in sudoers_seen[0]
    assert "NOPASSWD: ALL" not in sudoers_seen[0]
    build_script = (tmp_path / "tmp/arch-installer-aur/build_helper.py").read_text()
    assert "makepkg" in build_script
    assert "'-s', '--noconfirm'" in build_script
    assert "'-si'" not in build_script
    assert any(
        args[:4] == ["arch-chroot", str(tmp_path), "pacman", "-U"]
        for args, _ in calls
    )
    assert any(
        "yay" in args and "sublime-text-4" in args
        for args, _ in calls
    )
    assert not (tmp_path / "etc/sudoers.d/99-arch-installer-aur").exists()



def test_boot_options_use_sd_encrypt_uuid_without_uuid_prefix():
    from arch_installer.system import _boot_options

    encrypted = _boot_options(
        "filesystem-uuid",
        root_luks_uuid="11111111-2222-3333-4444-555555555555",
        nvidia_driver_active=True,
        plymouth_enabled=True,
    )
    assert encrypted == (
        "rd.luks.name=11111111-2222-3333-4444-555555555555=cryptroot "
        "root=/dev/mapper/cryptroot rw nvidia_drm.modeset=1 quiet splash "
        "loglevel=3 systemd.show_status=false rd.systemd.show_status=false "
        "udev.log_level=3 rd.udev.log_level=3 vt.global_cursor_default=0"
    )
    assert "rd.luks.name=UUID=" not in encrypted
    assert _boot_options("filesystem-uuid") == "root=UUID=filesystem-uuid rw"



def test_modemmanager_fcc_unlock_links_available_vendor_scripts(tmp_path):
    from arch_installer.system import _configure_modemmanager_fcc_unlock

    source = tmp_path / "usr/share/ModemManager/fcc-unlock.available.d"
    source.mkdir(parents=True)
    (source / "example").write_text("#!/bin/sh\nexit 0\n")
    destination = tmp_path / "etc/ModemManager/fcc-unlock.d"

    assert _configure_modemmanager_fcc_unlock(tmp_path) == []
    link = destination / "example"
    assert link.is_symlink()
    assert str(link.readlink()) == "/usr/share/ModemManager/fcc-unlock.available.d/example"


def test_modemmanager_fcc_unlock_preserves_existing_links_and_reports_missing_scripts(tmp_path):
    from arch_installer.system import _configure_modemmanager_fcc_unlock

    source = tmp_path / "usr/share/ModemManager/fcc-unlock.available.d"
    source.mkdir(parents=True)
    destination = tmp_path / "etc/ModemManager/fcc-unlock.d"
    destination.mkdir(parents=True)
    existing = destination / "already-there"
    existing.symlink_to("/custom/unlock-script")

    warnings = _configure_modemmanager_fcc_unlock(tmp_path)
    assert warnings
    assert str(existing.readlink()) == "/custom/unlock-script"


def test_plymouth_boot_options_suppress_kernel_and_systemd_status():
    from arch_installer.system import _boot_options

    options = _boot_options("root-fs", plymouth_enabled=True)
    assert "quiet splash" in options
    assert "loglevel=3" in options
    assert "systemd.show_status=false" in options
    assert "rd.systemd.show_status=false" in options
    assert "udev.log_level=3" in options
    assert "rd.udev.log_level=3" in options
    assert "vt.global_cursor_default=0" in options


def test_plain_boot_options_do_not_enable_quiet_mode():
    from arch_installer.system import _boot_options

    options = _boot_options("root-fs")
    assert "quiet" not in options
    assert "splash" not in options



def test_desktop_profiles_include_vulkan_diagnostics_but_cli_does_not():
    from arch_installer.models import DiskSelection, InstallPlan
    from arch_installer.system import DESKTOP_PACKAGES, _pacstrap_stages

    assert "vulkan-tools" in DESKTOP_PACKAGES
    plan = InstallPlan(
        profile="Minimal/CLI",
        disks=[DiskSelection("/dev/sda", "disk-1", "system")],
    )
    stages = _pacstrap_stages(plan, {"cpu_vendor": "Unknown", "gpus": []}, [], [])
    installed = {package for _, packages in stages for package in packages}
    assert "vulkan-tools" not in installed


def test_virtio_gpu_gets_virtio_vulkan_driver():
    from arch_installer.system import _gpu_packages

    packages = _gpu_packages({"gpus": ["Red Hat, Inc. Virtio GPU"]})
    assert packages == ["mesa", "vulkan-virtio"]
