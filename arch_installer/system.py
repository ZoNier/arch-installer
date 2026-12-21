"""Install and configure the target Arch Linux system."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from .models import InstallPlan
from .planner import load_catalog
from .runner import run, CommandError


BASE_PACKAGES = [
    "base", "linux-firmware", "sudo", "networkmanager", "man-db",
    "man-pages", "texinfo", "vim",
]
KERNEL_PACKAGES = {
    "linux": ["linux", "linux-headers"],
    "linux-lts": ["linux-lts", "linux-lts-headers"],
    "linux-zen": ["linux-zen", "linux-zen-headers"],
}
DESKTOP_PACKAGES = [
    "gnome", "gdm", "pipewire", "pipewire-alsa", "pipewire-pulse", "wireplumber",
]


def _write(root: Path, relative: str, content: str, mode: int = 0o644) -> None:
    path = root / relative.lstrip("/")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(mode)


def _microcode(hw: dict) -> list[str]:
    vendor = hw.get("cpu_vendor")
    if vendor == "AMD":
        return ["amd-ucode"]
    if vendor == "Intel":
        return ["intel-ucode"]
    return []


def _gpu_packages(hw: dict) -> list[str]:
    gpu = " ".join(hw.get("gpus", [])).lower()
    packages: list[str] = []
    if "nvidia" in gpu:
        packages.extend(["nvidia", "nvidia-utils"])
    if "amd" in gpu or "advanced micro devices" in gpu or "ati" in gpu:
        packages.extend(["mesa", "vulkan-radeon"])
    if "intel" in gpu:
        packages.extend(["mesa", "vulkan-intel"])
    return list(dict.fromkeys(packages))


def _selected_services(plan: InstallPlan) -> list[str]:
    catalog = load_catalog()
    selected = set(plan.components)
    services: list[str] = []
    for item in catalog["components"]:
        if item["id"] in selected:
            services.extend(item.get("services", []))
    return list(dict.fromkeys(services))


def _available_optional(packages: list[str]) -> tuple[list[str], list[str]]:
    available: list[str] = []
    warnings: list[str] = []
    for package in packages:
        result = run(["pacman", "-Si", package], check=False)
        if result.returncode == 0:
            available.append(package)
        else:
            warnings.append(f"Optional package unavailable in enabled official repositories: {package}")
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



def _steam_32bit_packages(hw: dict) -> list[str]:
    gpu = " ".join(hw.get("gpus", [])).lower()
    if "nvidia" in gpu:
        return ["lib32-nvidia-utils"]
    if "amd" in gpu or "advanced micro devices" in gpu or "ati" in gpu:
        return ["lib32-mesa", "lib32-vulkan-radeon"]
    if "intel" in gpu:
        return ["lib32-mesa", "lib32-vulkan-intel"]
    return ["lib32-mesa"]


def prepare_live_environment(plan: InstallPlan, hw: dict, *, mount_root: str = "/mnt") -> None:
    """Validate the live ISO and synchronize repositories before any disk erase."""
    required = [
        "pacman", "pacstrap", "genfstab", "arch-chroot", "sfdisk", "wipefs",
        "partprobe", "udevadm", "mkfs.fat", "mkfs.ext4", "mount", "findmnt",
        "blkid", "bootctl", "systemctl", "localectl",
    ]
    if plan.filesystem == "btrfs":
        required.append("mkfs.btrfs")
    missing = [name for name in required if shutil.which(name) is None]
    if missing:
        raise RuntimeError("Missing required Arch ISO tools: " + ", ".join(missing))
    zoneinfo = Path("/usr/share/zoneinfo") / plan.timezone
    if not zoneinfo.is_file():
        raise RuntimeError(f"Timezone does not exist in the live environment: {plan.timezone}")
    if run(["findmnt", "--mountpoint", mount_root, "--noheadings"], check=False).returncode == 0:
        raise RuntimeError(f"{mount_root} is already mounted; unmount it before starting.")
    if "steam" in plan.packages:
        _enable_multilib()
    run(["pacman", "-Sy", "--noconfirm"])


def install_target(
    plan: InstallPlan,
    hw: dict,
    *,
    root: str = "/mnt",
    user_password: str,
) -> list[str]:
    """Install and configure target OS. Password is consumed only via stdin."""
    errors = plan.validate()
    if errors:
        raise ValueError("Invalid installation plan: " + "; ".join(errors))
    if not user_password or "\n" in user_password or "\r" in user_password:
        raise ValueError("A non-empty single-line user password is required.")

    target = Path(root)
    if not target.is_dir():
        raise RuntimeError(f"Target root directory does not exist: {root}")
    mounted = run(["findmnt", "--mountpoint", root, "--noheadings"], check=False)
    if mounted.returncode != 0:
        raise RuntimeError(f"Target root {root} is not an exact mountpoint.")

    packages = list(BASE_PACKAGES)
    packages.extend(KERNEL_PACKAGES[plan.kernel])
    packages.extend(_microcode(hw))
    packages.extend(_gpu_packages(hw))
    if "steam" in plan.packages:
        packages.extend(_steam_32bit_packages(hw))
    desktop = plan.profile != "Minimal/CLI"
    if desktop:
        packages.extend(DESKTOP_PACKAGES)

    optional, warnings = _available_optional(list(dict.fromkeys(plan.packages)))
    packages.extend(optional)
    packages = list(dict.fromkeys(packages))

    run(["pacstrap", "-K", root, *packages])
    fstab = run(["genfstab", "-U", root]).stdout
    if not fstab.strip():
        raise RuntimeError("genfstab returned an empty fstab; refusing to continue.")
    _write(target, "/etc/fstab", fstab)

    _write(target, "/etc/hostname", plan.hostname + "\n")
    _write(target, "/etc/locale.gen", "".join(
        f"{locale} UTF-8\n" for locale in plan.locales
    ))
    default_locale = "en_US.UTF-8" if "en_US.UTF-8" in plan.locales else plan.locales[0]
    _write(target, "/etc/locale.conf", f"LANG={default_locale}\n")
    _write(target, "/etc/vconsole.conf", f"KEYMAP={plan.default_keymap}\n")
    _write(target, "/etc/sudoers.d/10-arch-installer", "%wheel ALL=(ALL:ALL) ALL\n", 0o440)

    run(["arch-chroot", root, "locale-gen"])
    run([
        "localectl", f"--root={root}", "set-x11-keymap",
        ",".join(plan.keymaps), "pc105", "", "grp:win_space_toggle",
    ])
    run(["arch-chroot", root, "ln", "-sf", f"/usr/share/zoneinfo/{plan.timezone}", "/etc/localtime"])
    run(["arch-chroot", root, "hwclock", "--systohc", "--utc"])
    run(["arch-chroot", root, "useradd", "--create-home", "--groups", "wheel", plan.username])
    run(
        ["arch-chroot", root, "chpasswd"],
        input_text=f"{plan.username}:{user_password}\n",
    )
    run(["arch-chroot", root, "visudo", "--check", "--file", "/etc/sudoers.d/10-arch-installer"])

    # systemd --root writes enablement symlinks without trying to contact the live systemd.
    critical_services = ["NetworkManager.service"]
    if desktop:
        critical_services.append("gdm.service")
    for service in critical_services:
        run(["systemctl", f"--root={root}", "enable", service])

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
            warnings.append(f"Could not enable optional service {service}: {(result.stderr or '').strip()}")

    # systemd-boot is installed into the mounted EFI system partition at /boot.
    run(["bootctl", f"--root={root}", "--esp-path=/boot", "install"])
    root_uuid = run(["blkid", "-s", "UUID", "-o", "value", str(_root_device_from_fstab(fstab, root))]).stdout.strip()
    if not root_uuid:
        raise RuntimeError("Could not determine root filesystem UUID for systemd-boot.")
    _write(target, "/boot/loader/loader.conf", "default arch.conf\ntimeout 3\nconsole-mode max\neditor no\n")
    _write(
        target,
        "/boot/loader/entries/arch.conf",
        "title Arch Linux\n"
        "linux /vmlinuz-" + plan.kernel + "\n"
        + ("initrd /" + ("amd-ucode.img" if hw.get("cpu_vendor") == "AMD" else "intel-ucode.img") + "\n"
           if hw.get("cpu_vendor") in {"AMD", "Intel"} else "")
        + "initrd /initramfs-" + plan.kernel + ".img\n"
        + f"options root=UUID={root_uuid} rw\n",
    )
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
                result = run(["findfs", source], check=False)
                if result.returncode == 0:
                    return result.stdout.strip()
            return source
    raise RuntimeError("Generated fstab has no root mount entry.")
