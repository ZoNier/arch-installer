"""Install and configure the target Arch Linux system."""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from collections.abc import Callable

from .models import InstallPlan
from .planner import load_catalog
from .runner import run


BASE_PACKAGES = [
    "base", "sudo", "networkmanager", "wpa_supplicant", "man-db",
    "man-pages", "texinfo", "nano", "zram-generator",
]
KERNEL_PACKAGES = {
    "linux-zen": ["linux-zen", "linux-zen-headers"],
}
DESKTOP_PACKAGES = [
    "gnome", "gdm", "pipewire", "pipewire-alsa", "pipewire-pulse", "wireplumber",
    "plymouth",
    "ntfs-3g", "ntfsprogs", "xfsprogs", "btrfs-progs",
    "f2fs-tools", "udftools", "dosfstools", "exfatprogs", "vulkan-tools",
]


def _write(root: Path, relative: str, content: str, mode: int = 0o644) -> None:
    path = root / relative.lstrip("/")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(mode)


def _mounts_below(root: str, mountpoints: list[str]) -> list[str]:
    """Return existing mountpoints at or below the installer target root."""
    prefix = root.rstrip("/") + "/"
    return sorted({
        point for point in mountpoints
        if point == root or point.startswith(prefix)
    })


def _secure_boot_enabled() -> bool:
    """Read the EFI SecureBoot variable without changing firmware state."""
    efivars = Path("/sys/firmware/efi/efivars")
    variables = list(efivars.glob("SecureBoot-*"))
    if not variables:
        return False
    try:
        data = variables[0].read_bytes()
    except OSError as exc:
        raise RuntimeError(f"Cannot inspect EFI SecureBoot state: {exc}") from exc
    if len(data) < 5:
        raise RuntimeError("EFI SecureBoot variable is malformed; refusing to guess.")
    return data[4] == 1


def _firmware_packages(hw: dict) -> list[str]:
    """Select firmware for detected CPU, GPUs and PCI network controllers."""
    packages = {"linux-firmware-other", "linux-firmware-whence"}
    cpu_vendor = hw.get("cpu_vendor")
    if cpu_vendor == "AMD":
        packages.add("linux-firmware-amd")

    gpu_text = " ".join(hw.get("gpus", [])).lower()
    if "nvidia" in gpu_text:
        packages.add("linux-firmware-nvidia")
    if "advanced micro devices" in gpu_text or re.search(r"\b(?:amd|ati)\b", gpu_text):
        packages.update({"linux-firmware-amdgpu", "linux-firmware-radeon"})
    if "intel" in gpu_text:
        packages.add("linux-firmware-intel")

    network_text = " ".join(hw.get("network_controllers", [])).lower()
    network_firmware = {
        "intel": ("intel",),
        "atheros": ("atheros", "qualcomm atheros"),
        "broadcom": ("broadcom", "cypress"),
        "mediatek": ("mediatek", "ralink"),
        "realtek": ("realtek",),
    }
    for package, markers in network_firmware.items():
        if any(marker in network_text for marker in markers):
            packages.add(f"linux-firmware-{package}")
    return sorted(packages)


def _pacstrap_stages(
    plan: InstallPlan,
    hw: dict,
    optional_packages: list[str],
    aur_packages: list[str],
) -> list[tuple[str, list[str]]]:
    """Build ordered, smaller pacstrap transactions for visible progress phases."""
    stages: list[tuple[str, list[str]]] = [
        ("Base system", list(BASE_PACKAGES)),
    ]
    system_packages = (
        KERNEL_PACKAGES[plan.kernel]
        + _firmware_packages(hw)
        + _microcode(hw)
        + (["cryptsetup"] if plan.encryption_enabled else [])
        + _gpu_packages(
            hw, plan.kernel, legacy_nvidia="nvidia-legacy-driver" in plan.components
        )
    )
    stages.append(("Kernel, firmware and hardware drivers", list(dict.fromkeys(system_packages))))
    if plan.profile != "Minimal/CLI":
        stages.append(("GNOME desktop and audio", list(DESKTOP_PACKAGES)))

    applications = list(optional_packages)
    if "steam" in plan.packages:
        applications.extend(_steam_32bit_packages(
            hw, legacy_nvidia="nvidia-legacy-driver" in plan.components
        ))
    if aur_packages:
        applications.extend(["base-devel", "git", "python"])
    if applications:
        stages.append(("Selected applications and tools", list(dict.fromkeys(applications))))
    return [(name, list(dict.fromkeys(pkgs))) for name, pkgs in stages if pkgs]


def _microcode(hw: dict) -> list[str]:
    vendor = hw.get("cpu_vendor")
    if vendor == "AMD":
        return ["amd-ucode"]
    if vendor == "Intel":
        return ["intel-ucode"]
    return []


def _nvidia_supported_model(gpu_text: str) -> bool:
    # Arch's current open kernel-module driver supports Turing and newer.
    return bool(re.search(
        r"\bRTX\b|\bGTX\s*16\d{2}\b|\b(?:TU|GA|AD|GH|GB)\d{3}\b|\bNV(?:160|170|180|190)\b",
        gpu_text,
        re.IGNORECASE,
    ))


def _gpu_packages(hw: dict, kernel: str = "linux", *, legacy_nvidia: bool = False) -> list[str]:
    gpu = " ".join(hw.get("gpus", []))
    lower = gpu.lower()
    packages: list[str] = []
    if "nvidia" in lower:
        if legacy_nvidia:
            # The explicitly selected 580xx AUR component supplies NVIDIA userspace and modules.
            packages.append("mesa")
        elif _nvidia_supported_model(gpu):
            driver = {
                "linux": "nvidia-open",
                "linux-lts": "nvidia-open-lts",
                "linux-zen": "nvidia-open-dkms",
            }.get(kernel, "nvidia-open-dkms")
            packages.extend([driver, "nvidia-utils"])
            if "intel" in lower or "advanced micro devices" in lower or re.search(r"\b(?:amd|ati)\b", lower):
                packages.append("nvidia-prime")
        else:
            # Nouveau is the safe in-tree fallback for older NVIDIA generations.
            packages.append("mesa")
    if "advanced micro devices" in lower or re.search(r"\b(?:amd|ati)\b", lower):
        packages.extend(["mesa", "vulkan-radeon"])
    if "intel" in lower:
        packages.extend(["mesa", "vulkan-intel"])
    if "virtio" in lower:
        packages.extend(["mesa", "vulkan-virtio"])
    return list(dict.fromkeys(packages))
def _gpu_warnings(hw: dict, plan: InstallPlan | None = None) -> list[str]:
    gpu = " ".join(hw.get("gpus", []))
    if plan and "nvidia-legacy-driver" in plan.components:
        return []
    if "nvidia" in gpu.lower() and not _nvidia_supported_model(gpu):
        return [
            "Legacy/unknown NVIDIA GPU: using the in-kernel Nouveau driver with Mesa. "
            "For Volta/Pascal/Maxwell cards, or supported Turing/Ampere/Ada systems with issues on nvidia-open, select the optional NVIDIA Legacy Proprietary Driver (580xx) component. Nouveau performance may be limited."
        ]
    return []


def _selected_repositories(plan: InstallPlan) -> set[str]:
    selected = set(plan.components)
    repositories: set[str] = set()
    for item in load_catalog()["components"]:
        if item["id"] in selected:
            repositories.update(item.get("repositories", []))
    return repositories


def _selected_aur_packages(plan: InstallPlan) -> list[str]:
    selected = set(plan.components)
    candidates: list[str] = []
    for item in load_catalog()["components"]:
        if item["id"] in selected and item.get("source") == "aur":
            candidates.extend(item.get("packages", []))
    if "nvidia-legacy-driver" in selected and "steam" in plan.packages:
        candidates.append("lib32-nvidia-580xx-utils")
    official = _available_official_packages(candidates)
    return [package for package in dict.fromkeys(candidates) if package not in official]


def _selected_services(plan: InstallPlan) -> list[str]:
    catalog = load_catalog()
    selected = set(plan.components)
    services: list[str] = []
    for item in catalog["components"]:
        if item["id"] in selected:
            services.extend(item.get("services", []))
    return list(dict.fromkeys(services))


def _available_official_packages(packages: list[str]) -> set[str]:
    """Resolve many official packages with one sync-database query."""
    unique = list(dict.fromkeys(packages))
    if not unique:
        return set()
    result = run(["pacman", "-Si", *unique], check=False, quiet=True)
    return set(re.findall(r"(?m)^Name\s*:\s*(\S+)\s*$", result.stdout))


def _available_groups(groups: list[str]) -> set[str]:
    available: set[str] = set()
    for group in dict.fromkeys(groups):
        result = run(["pacman", "-Sg", group], check=False, quiet=True)
        if result.returncode == 0 and result.stdout.strip():
            available.add(group)
    return available


def _repo_item_available(name: str) -> bool:
    # Keep a small single-item helper for callers and tests.
    if name in {"gnome", "base-devel"}:
        return name in _available_groups([name])
    return name in _available_official_packages([name])


def _available_optional(packages: list[str]) -> tuple[list[str], list[str]]:
    available_set = _available_official_packages(packages)
    available = [package for package in dict.fromkeys(packages) if package in available_set]
    warnings = [
        f"Optional package unavailable in enabled official repositories: {package}"
        for package in dict.fromkeys(packages) if package not in available_set
    ]
    return available, warnings


def _enable_multilib() -> None:
    config = Path("/etc/pacman.conf")
    if not config.exists():
        raise RuntimeError("/etc/pacman.conf is missing; cannot enable multilib.")
    text = config.read_text(encoding="utf-8")
    if re.search(r"(?m)^\[multilib\]\s*$", text):
        return
    match = re.search(r"(?m)^#\[multilib\]\s*\n((?:#.*\n|\s*\n)*)", text)
    if not match:
        raise RuntimeError("Could not safely locate the commented [multilib] section in pacman.conf.")
    section = match.group(0).replace("#[multilib]", "[multilib]", 1)
    section = re.sub(r"(?m)^#(Include\s*=\s*/etc/pacman.d/mirrorlist\s*)$", r"\1", section, count=1)
    if re.search(r"(?m)^\s*Include\s*=\s*/etc/pacman.d/mirrorlist", section) is None:
        raise RuntimeError("The multilib mirrorlist Include line is missing; refusing to guess.")
    config.write_text(text[:match.start()] + section + text[match.end():], encoding="utf-8")



def _steam_32bit_packages(hw: dict, *, legacy_nvidia: bool = False) -> list[str]:
    gpu = " ".join(hw.get("gpus", [])).lower()
    packages = []
    if "nvidia" in gpu and legacy_nvidia:
        pass  # The matching lib32 legacy package is selected from the AUR catalog.
    elif "nvidia" in gpu and _nvidia_supported_model(" ".join(hw.get("gpus", []))):
        packages.append("lib32-nvidia-utils")
    elif "nvidia" in gpu:
        packages.append("lib32-mesa")
    if "advanced micro devices" in gpu or re.search(r"\b(?:amd|ati)\b", gpu):
        packages.extend(["lib32-mesa", "lib32-vulkan-radeon"])
    if "intel" in gpu:
        packages.extend(["lib32-mesa", "lib32-vulkan-intel"])
    if not packages and not legacy_nvidia:
        packages.append("lib32-mesa")
    return list(dict.fromkeys(packages))


def prepare_live_environment(plan: InstallPlan, hw: dict, *, mount_root: str = "/mnt") -> list[str]:
    """Validate the live ISO and synchronize repositories before any disk erase."""
    plan_errors = plan.validate()
    if plan_errors:
        raise ValueError("Invalid installation plan: " + "; ".join(plan_errors))
    required = [
        "pacman", "pacstrap", "genfstab", "arch-chroot", "sfdisk", "wipefs",
        "blockdev", "udevadm", "mount", "findmnt", "blkid", "bootctl",
        "systemctl",
    ]
    missing = [name for name in required if shutil.which(name) is None]
    if missing:
        raise RuntimeError("Missing required Arch ISO tools: " + ", ".join(missing))
    zoneinfo = Path("/usr/share/zoneinfo") / plan.timezone
    if not zoneinfo.is_file():
        raise RuntimeError(f"Timezone does not exist in the live environment: {plan.timezone}")
    if _secure_boot_enabled():
        raise RuntimeError(
            "UEFI Secure Boot is enabled, but this installer does not configure a signed boot chain. "
            "Disable Secure Boot in firmware before installing."
        )
    mount_result = run(
        ["findmnt", "--raw", "--noheadings", "--output", "TARGET"],
        check=False,
    )
    if mount_result.returncode:
        raise RuntimeError("Cannot inspect current mountpoints; refusing to modify disks.")
    stale_mounts = _mounts_below(mount_root, mount_result.stdout.splitlines())
    if stale_mounts:
        raise RuntimeError(
            f"{mount_root} or its subdirectories are already mounted: "
            + ", ".join(stale_mounts)
            + ". Unmount them before starting."
        )
    gpu_text = " ".join(hw.get("gpus", []))
    if "nvidia-legacy-driver" in plan.components:
        if "nvidia" not in gpu_text.lower():
            raise RuntimeError("The legacy NVIDIA driver was selected, but no NVIDIA GPU was detected.")
        if re.search(r"\b(?:GK|GF|GB)\d{2,3}\b|\bRTX\s*50\d{2}\b|\bGTX\s*(?:6\d{2}|7[6-9]\d)\b|kepler|fermi|blackwell", gpu_text, re.I):
            raise RuntimeError(
                "The selected 580xx AUR driver does not support this detected GPU generation. "
                "Use the automatic driver or Nouveau fallback."
            )

    selected_repositories = _selected_repositories(plan)
    if "multilib" in selected_repositories:
        _enable_multilib()
    run(["pacman", "-Sy", "--noconfirm"])
    aur_packages = _selected_aur_packages(plan)
    if aur_packages and plan.aur_helper not in {"paru", "yay"}:
        raise RuntimeError("An AUR component is selected but no supported AUR helper is configured.")

    formatter_packages = []
    if shutil.which("mkfs.fat") is None:
        formatter_packages.append("dosfstools")
    if shutil.which("mkfs.ext4") is None:
        formatter_packages.append("e2fsprogs")
    if plan.filesystem == "btrfs" and shutil.which("mkfs.btrfs") is None:
        formatter_packages.append("btrfs-progs")
    if plan.encryption_enabled and shutil.which("cryptsetup") is None:
        formatter_packages.append("cryptsetup")
    if formatter_packages:
        run(["pacman", "-S", "--needed", "--noconfirm", *list(dict.fromkeys(formatter_packages))])
    if plan.encryption_enabled and shutil.which("cryptsetup") is None:
        raise RuntimeError("cryptsetup could not be installed in the live environment; disks were not touched.")
    formatters = ["mkfs.fat", "mkfs.ext4"]
    if plan.filesystem == "btrfs":
        formatters.append("mkfs.btrfs")
    missing_formatters = [name for name in formatters if shutil.which(name) is None]
    if missing_formatters:
        raise RuntimeError("Could not prepare filesystem tools: " + ", ".join(missing_formatters))

    critical = list(BASE_PACKAGES)
    critical.extend(KERNEL_PACKAGES[plan.kernel])
    critical.extend(_firmware_packages(hw))
    critical.extend(_microcode(hw))
    if plan.encryption_enabled:
        critical.append("cryptsetup")
    legacy_nvidia = "nvidia-legacy-driver" in plan.components
    critical.extend(_gpu_packages(hw, plan.kernel, legacy_nvidia=legacy_nvidia))
    if plan.profile != "Minimal/CLI":
        critical.extend(DESKTOP_PACKAGES)
    if "steam" in plan.packages:
        critical.append("steam")
        critical.extend(_steam_32bit_packages(
            hw, legacy_nvidia="nvidia-legacy-driver" in plan.components
        ))
    if aur_packages:
        critical.extend(["git", "python"])
        if run(["pacman", "-Sg", "base-devel"], check=False).returncode != 0:
            raise RuntimeError("The base-devel package group is unavailable; disks were not touched.")
    critical = list(dict.fromkeys(critical))
    required_groups = [name for name in critical if name in {"gnome", "base-devel"}]
    required_packages = [name for name in critical if name not in {"gnome", "base-devel"}]
    available_groups = _available_groups(required_groups)
    available_packages = _available_official_packages(required_packages)
    missing_packages = [
        package for package in required_groups if package not in available_groups
    ] + [
        package for package in required_packages if package not in available_packages
    ]
    if missing_packages:
        raise RuntimeError(
            "Critical packages are unavailable; disks were not touched: "
            + ", ".join(missing_packages)
        )

    warnings = _gpu_warnings(hw, plan)
    selected_vm = {"vm-boxes", "vm-manager", "vm-cockpit"} & set(plan.components)
    if selected_vm and not hw.get("kvm"):
        warnings.append(
            "KVM is unavailable (/dev/kvm missing). Virtual machines may run without hardware acceleration."
        )
    aur_set = set(aur_packages)
    selected_optional = [package for package in plan.packages if package not in aur_set]
    _, package_warnings = _available_optional(list(dict.fromkeys(selected_optional)))
    warnings.extend(package_warnings)
    return list(dict.fromkeys(warnings))



def _crypt_backing_device(mapper_name: str) -> str:
    result = run(["cryptsetup", "status", mapper_name])
    match = re.search(r"(?m)^\s*device:\s*(\S+)\s*$", result.stdout)
    if not match:
        raise RuntimeError(f"Could not determine the backing device for {mapper_name}.")
    return match.group(1)


def _luks_uuid(mapper_name: str) -> str:
    device = _crypt_backing_device(mapper_name)
    result = run(["cryptsetup", "luksUUID", device])
    value = result.stdout.strip()
    if not re.fullmatch(r"[0-9a-fA-F-]{32,36}", value):
        raise RuntimeError(f"Could not determine a valid LUKS UUID for {mapper_name}.")
    return value


def _configure_luks_initramfs(root: str, target: Path, *, separate_home: bool) -> str:
    config = target / "etc/mkinitcpio.conf"
    if not config.is_file():
        raise RuntimeError("LUKS2 is enabled but /etc/mkinitcpio.conf is missing.")
    text = config.read_text(encoding="utf-8")
    match = re.search(r"(?m)^HOOKS=\(([^)]*)\)\s*$", text)
    if not match:
        raise RuntimeError("Could not safely locate the HOOKS array for LUKS2.")
    hooks = match.group(1).split()
    if "systemd" not in hooks:
        raise RuntimeError("LUKS2 setup requires the systemd mkinitcpio hook.")
    if "sd-encrypt" not in hooks:
        insert_at = hooks.index("block") + 1 if "block" in hooks else hooks.index("systemd") + 1
        hooks.insert(insert_at, "sd-encrypt")
    replacement = "HOOKS=(" + " ".join(hooks) + ")"
    text = text[:match.start()] + replacement + text[match.end():]
    config.write_text(text, encoding="utf-8")

    root_uuid = _luks_uuid("cryptroot")
    crypttab_lines = []
    if separate_home:
        home_uuid = _luks_uuid("crypthome")
        crypttab_lines.append(
            f"crypthome UUID={home_uuid} none luks,x-initrd.attach\n"
        )
    _write(target, "/etc/crypttab", "".join(crypttab_lines))
    run(["arch-chroot", root, "mkinitcpio", "-P"], stream_output=True)
    return root_uuid


def _configure_modemmanager_fcc_unlock(target: Path) -> list[str]:
    """Link ModemManager's packaged FCC unlock scripts into its activation directory."""
    source_dir = target / "usr/share/ModemManager/fcc-unlock.available.d"
    destination_dir = target / "etc/ModemManager/fcc-unlock.d"
    if not source_dir.is_dir():
        return [
            "ModemManager was selected, but its FCC unlock script directory is missing; "
            "automatic modem unlock may not be available."
        ]

    destination_dir.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []
    scripts = sorted(path for path in source_dir.iterdir() if path.is_file())
    for source in scripts:
        destination = destination_dir / source.name
        if destination.exists() or destination.is_symlink():
            continue
        try:
            destination.symlink_to(
                Path("/usr/share/ModemManager/fcc-unlock.available.d") / source.name
            )
        except OSError as exc:
            warnings.append(
                f"Could not enable ModemManager FCC unlock script {source.name}: {exc}"
            )
    if not scripts:
        warnings.append(
            "ModemManager FCC unlock directory is empty; no vendor unlock scripts were linked."
        )
    return warnings


def _configure_desktop_appearance(target: Path, root: str) -> None:
    """Set system-wide GNOME defaults for the first login of every user."""
    icons = target / "usr/share/icons"
    themes = target / "usr/share/themes"
    icon_theme = "Papirus-Dark" if (icons / "Papirus-Dark").is_dir() else "Adwaita"
    cursor_theme = "Adwaita"
    for candidate in sorted(icons.iterdir()) if icons.is_dir() else []:
        if candidate.is_dir() and "qogir" in candidate.name.lower() and (candidate / "cursors").is_dir():
            cursor_theme = candidate.name
            break
    gtk_theme = "adw-gtk3-dark" if (themes / "adw-gtk3-dark").is_dir() else "Adwaita"
    _write(
        target,
        "/etc/dconf/db/local.d/00-appearance",
        "[org/gnome/desktop/interface]\n"
        "color-scheme='prefer-dark'\n"
        f"gtk-theme='{gtk_theme}'\n"
        f"icon-theme='{icon_theme}'\n"
        f"cursor-theme='{cursor_theme}'\n",
    )
    _write(
        target,
        "/etc/gtk-3.0/settings.ini",
        "[Settings]\n"
        f"gtk-theme-name={gtk_theme}\n"
        f"gtk-icon-theme-name={icon_theme}\n"
        "gtk-application-prefer-dark-theme=1\n",
    )
    run(["arch-chroot", root, "dconf", "update"])


def _configure_keyboard(target: Path, plan: InstallPlan) -> None:
    """Write console and X11 keyboard settings without host-side localectl."""
    _write(target, "/etc/vconsole.conf", f"KEYMAP={plan.default_keymap}\n")
    _write(
        target,
        "/etc/X11/xorg.conf.d/00-keyboard.conf",
        'Section "InputClass"\n'
        '    Identifier "system-keyboard"\n'
        '    MatchIsKeyboard "on"\n'
        f'    Option "XkbLayout" "{",".join(plan.keymaps)}"\n'
        '    Option "XkbOptions" "grp:win_space_toggle"\n'
        'EndSection\n',
    )

def _configure_zram(target: Path) -> None:
    """Configure compressed RAM swap; no disk-backed swap partition is created."""
    _write(
        target,
        "/etc/systemd/zram-generator.conf",
        "[zram0]\n"
        "zram-size = min(ram / 2, 8192)\n"
        "compression-algorithm = zstd\n",
    )

def _boot_options(
    root_uuid: str,
    *,
    root_luks_uuid: str | None = None,
    nvidia_driver_active: bool = False,
    plymouth_enabled: bool = False,
) -> str:
    if root_luks_uuid:
        options = (
            f"rd.luks.name={root_luks_uuid}=cryptroot "
            "root=/dev/mapper/cryptroot rw"
        )
    else:
        options = f"root=UUID={root_uuid} rw"
    if nvidia_driver_active:
        options += " nvidia_drm.modeset=1"
    if plymouth_enabled:
        options += (
            " quiet splash loglevel=3"
            " systemd.show_status=false rd.systemd.show_status=false"
            " udev.log_level=3 rd.udev.log_level=3"
            " vt.global_cursor_default=0"
        )
    return options


def install_target(
    plan: InstallPlan,
    hw: dict,
    *,
    root: str = "/mnt",
    user_password: str,
    progress_callback: Callable[[int, str], None] | None = None,
) -> list[str]:
    """Install and configure target OS. Password is consumed only via stdin."""
    errors = plan.validate()
    if errors:
        raise ValueError("Invalid installation plan: " + "; ".join(errors))
    if not user_password or any(char in user_password for char in ("\n", "\r", "\0")):
        raise ValueError("A non-empty single-line user password is required.")

    aur_packages = _selected_aur_packages(plan)
    if aur_packages and plan.aur_helper not in {"paru", "yay"}:
        raise ValueError("AUR packages are selected but no AUR helper is configured.")
    plan_errors = plan.validate()
    if plan_errors:
        raise ValueError("Invalid installation plan: " + "; ".join(plan_errors))
    target = Path(root)
    if not target.is_dir():
        raise RuntimeError(f"Target root directory does not exist: {root}")
    mounted = run(["findmnt", "--mountpoint", root, "--noheadings"], check=False)
    if mounted.returncode != 0:
        raise RuntimeError(f"Target root {root} is not an exact mountpoint.")
    boot_mounted = run(["findmnt", "--mountpoint", f"{root}/boot", "--noheadings"], check=False)
    if boot_mounted.returncode != 0:
        raise RuntimeError("EFI system partition is not mounted at /boot; bootloader setup aborted.")
    for disk in plan.disks:
        if disk.role == "home":
            mountpoint = f"{root}/home"
        elif disk.role == "data":
            mountpoint = f"{root}/data/{disk.data_name}"
        else:
            continue
        if run(["findmnt", "--mountpoint", mountpoint, "--noheadings"], check=False).returncode != 0:
            raise RuntimeError(f"Selected {disk.role} filesystem is not mounted at {mountpoint}.")

    desktop = plan.profile != "Minimal/CLI"
    warnings = _gpu_warnings(hw, plan)
    optional_selected = [package for package in plan.packages if package not in aur_packages]
    optional, package_warnings = _available_optional(list(dict.fromkeys(optional_selected)))
    warnings.extend(package_warnings)
    installed_optional = set(optional)
    stages = _pacstrap_stages(plan, hw, optional, aur_packages)
    progress_ranges = {
        "Base system": (36, 44, "Installing base system"),
        "Kernel, firmware and hardware drivers": (
            44, 56, "Installing kernel, selected firmware and hardware drivers"
        ),
        "GNOME desktop and audio": (56, 68, "Installing GNOME desktop and audio"),
        "Selected applications and tools": (
            68, 74, "Installing selected applications and tools"
        ),
    }
    for index, (stage_name, stage_packages) in enumerate(stages):
        start, finish, description = progress_ranges[stage_name]
        if progress_callback:
            progress_callback(
                start,
                f"Package stage {index + 1}/{len(stages)}: {description}…",
            )
        run(["pacstrap", "-K", root, *stage_packages], stream_output=True)
        if progress_callback:
            progress_callback(finish, f"Completed: {stage_name}.")

    if progress_callback:
        progress_callback(76, "All package groups installed. Generating filesystem table…")
    fstab = run(["genfstab", "-U", root]).stdout
    if not fstab.strip():
        raise RuntimeError("genfstab returned an empty fstab; refusing to continue.")
    _write(target, "/etc/fstab", fstab)

    _write(target, "/etc/hostname", plan.hostname + "\n")
    _write(target, "/etc/hosts",
           "127.0.0.1 localhost\n"
           "::1 localhost\n"
           f"127.0.1.1 {plan.hostname}.localdomain {plan.hostname}\n")
    _write(target, "/etc/locale.gen", "".join(
        f"{locale} UTF-8\n" for locale in plan.locales
    ))
    default_locale = "en_US.UTF-8" if "en_US.UTF-8" in plan.locales else plan.locales[0]
    _write(target, "/etc/locale.conf", f"LANG={default_locale}\n")
    _configure_zram(target)
    _write(target, "/etc/sudoers.d/10-arch-installer", "%wheel ALL=(ALL:ALL) ALL\n", 0o440)

    run(["arch-chroot", root, "locale-gen"])
    _configure_keyboard(target, plan)

    if progress_callback:
        progress_callback(78, "Locales and keyboard layouts configured.")

    if desktop:
        sources = ", ".join(f"('xkb', '{layout}')" for layout in plan.keymaps)
        _write(
            target,
            "/etc/dconf/db/local.d/00-keyboard",
            "[org/gnome/desktop/input-sources]\n"
            f"sources=[{sources}]\n"
            "xkb-options=['grp:win_space_toggle']\n",
        )
    run(["arch-chroot", root, "ln", "-sf", f"/usr/share/zoneinfo/{plan.timezone}", "/etc/localtime"])
    run(["arch-chroot", root, "hwclock", "--systohc", "--utc"])
    run(["arch-chroot", root, "useradd", "--create-home", "--shell", "/bin/bash", "--groups", "wheel", plan.username])
    if any(component in plan.components for component in {"vm-boxes", "vm-manager", "vm-cockpit"}):
        groups = ["libvirt", "kvm"]
        for group in groups:
            if run(["arch-chroot", root, "getent", "group", group], check=False).returncode == 0:
                run(["arch-chroot", root, "usermod", "-aG", group, plan.username])
    run(
        ["arch-chroot", root, "chpasswd"],
        input_text=f"{plan.username}:{user_password}\n",
    )
    run(["arch-chroot", root, "visudo", "--check", "--file", "/etc/sudoers.d/10-arch-installer"])
    if progress_callback:
        progress_callback(82, "User account and sudo configuration completed.")

    if aur_packages:
        if progress_callback:
            progress_callback(84, "Building selected AUR packages…")
        warnings.extend(_install_aur_packages(
            root, plan.username, plan.aur_helper, aur_packages
        ))
        if progress_callback:
            progress_callback(88, "Selected AUR package stage completed.")

    if desktop:
        _configure_desktop_appearance(target, root)

    # systemd --root writes enablement symlinks without trying to contact the live systemd.
    critical_services = ["NetworkManager.service", "systemd-timesyncd.service"]
    if desktop:
        critical_services.append("gdm.service")
    for service in critical_services:
        run(["systemctl", f"--root={root}", "enable", service])

    if progress_callback:
        progress_callback(90, "Core services configured.")

    root_luks_uuid = None
    if plan.encryption_enabled:
        separate_home = any(disk.role == "home" for disk in plan.disks)
        root_luks_uuid = _configure_luks_initramfs(
            root, target, separate_home=separate_home
        )

    if "modemmanager" in plan.components:
        warnings.extend(_configure_modemmanager_fcc_unlock(target))

    optional_services = _selected_services(plan)
    for service in optional_services:
        unit_paths = [
            target / "usr/lib/systemd/system" / service,
            target / "etc/systemd/system" / service,
        ]
        if not any(path.exists() for path in unit_paths):
            warnings.append(f"Service unit unavailable; not enabled: {service}")
            continue
        result = run(["systemctl", f"--root={root}", "enable", service], check=False)
        if result.returncode:
            warnings.append(f"Could not enable optional service {service}: {(result.stderr or result.stdout or '').strip()}")

    if progress_callback:
        progress_callback(92, "Configuring drivers and optional components…")

    gpu_text = " ".join(hw.get("gpus", []))
    nvidia_driver_package = None
    nvidia_driver_active = False
    if "nvidia" in gpu_text.lower():
        if "nvidia-legacy-driver" in plan.components:
            nvidia_driver_package = "nvidia-580xx-dkms"
        elif _nvidia_supported_model(gpu_text):
            nvidia_driver_package = {
                "linux": "nvidia-open",
                "linux-lts": "nvidia-open-lts",
                "linux-zen": "nvidia-open-dkms",
            }[plan.kernel]
        elif "nvidia-legacy-driver" in plan.components:
            nvidia_driver_package = "nvidia-580xx-dkms"
    if nvidia_driver_package:
        installed = run(
            ["pacman", f"--root={root}", "-Q", nvidia_driver_package],
            check=False,
        ).returncode == 0
        if installed:
            nvidia_driver_active = True
            _configure_nvidia_initramfs(root, target, gpu_text)
        else:
            warnings.append(
                f"NVIDIA driver package {nvidia_driver_package} was not installed; "
                "using the kernel's fallback graphics driver."
            )

    if desktop:
        _configure_plymouth(root, target)

    if progress_callback:
        progress_callback(96, "Installing bootloader and validating boot files…")

    # Refuse to write a boot entry if the selected kernel/initramfs was not installed.
    kernel_image = target / "boot" / f"vmlinuz-{plan.kernel}"
    initramfs_image = target / "boot" / f"initramfs-{plan.kernel}.img"
    if not kernel_image.is_file() or not initramfs_image.is_file():
        raise RuntimeError("Kernel or initramfs image is missing from /boot; bootloader setup aborted.")
    microcode_image = None
    if hw.get("cpu_vendor") == "AMD":
        microcode_image = target / "boot/amd-ucode.img"
    elif hw.get("cpu_vendor") == "Intel":
        microcode_image = target / "boot/intel-ucode.img"
    if microcode_image is not None and not microcode_image.is_file():
        raise RuntimeError(f"CPU microcode image is missing: {microcode_image.name}")

    # systemd-boot is installed into the mounted EFI system partition at /boot.
    run(["bootctl", f"--root={root}", "--esp-path=/boot", "install"])
    root_uuid = run(["blkid", "-s", "UUID", "-o", "value", str(_root_device_from_fstab(fstab, root))]).stdout.strip()
    if not root_uuid:
        raise RuntimeError("Could not determine root filesystem UUID for systemd-boot.")
    _write(target, "/boot/loader/loader.conf", "default arch.conf\ntimeout 0\nconsole-mode max\neditor no\n")
    _write(
        target,
        "/boot/loader/entries/arch.conf",
        "title Arch Linux\n"
        "linux /vmlinuz-" + plan.kernel + "\n"
        + ("initrd /" + ("amd-ucode.img" if hw.get("cpu_vendor") == "AMD" else "intel-ucode.img") + "\n"
           if hw.get("cpu_vendor") in {"AMD", "Intel"} else "")
        + "initrd /initramfs-" + plan.kernel + ".img\n"
        + "options " + _boot_options(
            root_uuid,
            root_luks_uuid=root_luks_uuid,
            nvidia_driver_active=nvidia_driver_active,
            plymouth_enabled=desktop,
        ) + "\n",
    )
    if progress_callback:
        progress_callback(99, "Final checks completed.")
    return warnings


def _configure_nvidia_initramfs(root: str, target: Path, gpu_text: str) -> None:
    config = target / "etc/mkinitcpio.conf"
    if not config.is_file():
        raise RuntimeError("NVIDIA driver was installed but mkinitcpio.conf is missing.")
    text = config.read_text(encoding="utf-8")
    modules_match = re.search(r"(?m)^MODULES=\(([^)]*)\)\s*$", text)
    hooks_match = re.search(r"(?m)^HOOKS=\(([^)]*)\)\s*$", text)
    if not modules_match or not hooks_match:
        raise RuntimeError("Could not safely locate MODULES/HOOKS arrays in mkinitcpio.conf.")

    modules = modules_match.group(1).split()
    required_modules = ["nvidia", "nvidia_modeset", "nvidia_uvm", "nvidia_drm"]
    lower_gpu = gpu_text.lower()
    if "intel" in lower_gpu:
        required_modules.append("i915")
    if "advanced micro devices" in lower_gpu or re.search(r"\b(?:amd|ati)\b", lower_gpu):
        required_modules.append("amdgpu")
    for module in required_modules:
        if module not in modules:
            modules.append(module)

    hooks = [hook for hook in hooks_match.group(1).split() if hook != "kms"]
    modules_replacement = "MODULES=(" + " ".join(modules) + ")"
    hooks_replacement = "HOOKS=(" + " ".join(hooks) + ")"
    text = text[:modules_match.start()] + modules_replacement + text[modules_match.end():]
    hooks_match = re.search(r"(?m)^HOOKS=\(([^)]*)\)\s*$", text)
    text = text[:hooks_match.start()] + hooks_replacement + text[hooks_match.end():]
    config.write_text(text, encoding="utf-8")
    run(["arch-chroot", root, "mkinitcpio", "-P"], stream_output=True)


def _configure_plymouth(root: str, target: Path) -> None:
    config = target / "etc/mkinitcpio.conf"
    if not config.is_file():
        raise RuntimeError("Plymouth was selected but /etc/mkinitcpio.conf is missing.")
    text = config.read_text(encoding="utf-8")
    match = re.search(r"(?m)^HOOKS=\(([^)]*)\)\s*$", text)
    if not match:
        raise RuntimeError("Could not safely locate the HOOKS array in mkinitcpio.conf.")
    hooks = match.group(1).split()
    if "plymouth" not in hooks:
        insert_at = hooks.index("block") if "block" in hooks else (
            hooks.index("filesystems") if "filesystems" in hooks else -1
        )
        if insert_at < 0:
            raise RuntimeError("No safe insertion point for the Plymouth initramfs hook.")
        hooks.insert(insert_at, "plymouth")
    replacement = "HOOKS=(" + " ".join(hooks) + ")"
    text = text[:match.start()] + replacement + text[match.end():]
    config.write_text(text, encoding="utf-8")
    run(["arch-chroot", root, "mkinitcpio", "-P"], stream_output=True)


def _install_aur_packages(root: str, username: str, helper: str, packages: list[str]) -> list[str]:
    """Build and install an AUR helper without relying on an interactive TTY."""
    warnings: list[str] = []
    target = Path(root)
    sudoers = target / "etc/sudoers.d/99-arch-installer-aur"
    build_parent = "/tmp/arch-installer-aur"
    build_dir = f"{build_parent}/{helper}"
    sudoers.write_text(
        f"Defaults:{username} !authenticate\n"
        f"{username} ALL=(root) NOPASSWD: /usr/bin/pacman\n",
        encoding="utf-8",
    )
    sudoers.chmod(0o440)
    try:
        run(["arch-chroot", root, "visudo", "--check", "--file", "/etc/sudoers.d/99-arch-installer-aur"])
        run(["arch-chroot", root, "install", "-d", "-o", username, "-g", username, build_parent])
        run([
            "arch-chroot", root, "runuser", "-u", username, "--", "git", "clone",
            "--depth", "1", f"https://aur.archlinux.org/{helper}.git", build_dir,
        ], stream_output=True)

        # makepkg builds as the unprivileged target user. -s may use the
        # temporary pacman-only sudoers rule to install declared dependencies.
        build_script = target / build_parent.lstrip("/") / "build_helper.py"
        build_script.write_text(
            "import os\n"
            f"os.chdir({build_dir!r})\n"
            "os.execvp('makepkg', ['makepkg', '-s', '--noconfirm'])\n",
            encoding="utf-8",
        )
        run([
            "arch-chroot", root, "runuser", "-u", username, "--",
            "python", f"{build_parent}/build_helper.py",
        ], stream_output=True)

        # Install the built helper package as root; makepkg -si is deliberately
        # avoided because its sudo/TTY handoff is unreliable inside arch-chroot.
        package_dir = target / build_dir.lstrip("/")
        archives = sorted(
            path for path in package_dir.glob(f"{helper}-*.pkg.tar.*")
            if "-debug-" not in path.name
        )
        if len(archives) != 1:
            raise RuntimeError(
                f"Expected exactly one built {helper} package, found {len(archives)}."
            )
        run(["arch-chroot", root, "pacman", "-U", "--noconfirm",
             f"{build_dir}/{archives[0].name}"], stream_output=True)

        for package in packages:
            result = run(
                ["arch-chroot", root, "runuser", "-u", username, "--",
                 helper, "-S", "--needed", "--noconfirm", package],
                check=False, stream_output=True,
            )
            if result.returncode:
                warnings.append(
                    f"AUR package installation failed for {package}: {(result.stderr or result.stdout or '').strip()}"
                )
    except Exception as exc:
        warnings.append(f"AUR helper/package setup failed; selected AUR packages were skipped: {exc}")
    finally:
        sudoers.unlink(missing_ok=True)
        run(["arch-chroot", root, "rm", "-rf", build_parent], check=False)
        run(["arch-chroot", root, "visudo", "--check"], check=False)
    return warnings

def _root_device_from_fstab(fstab: str, root: str) -> str:
    """Resolve the source mounted at target / from generated fstab."""
    for line in fstab.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split()
        if len(fields) >= 2 and fields[1] == "/":
            source = fields[0]
            if source.startswith("UUID="):
                # Resolve the UUID back to a device for blkid's UUID query.
                result = run(["blkid", "-U", source.removeprefix("UUID=")], check=False)
                if result.returncode == 0:
                    return result.stdout.strip()
            return source
    raise RuntimeError("Generated fstab has no root mount entry.")
