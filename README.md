# Arch Linux Installer

A keyboard-driven installer for **Arch Linux** with a simple Urwid-based terminal interface.

It is designed for the official Arch Linux ISO and currently supports **x86_64 systems booted in UEFI mode**.

## Quick start

Boot the official Arch Linux ISO in UEFI mode, connect to the internet, open a root shell and run:

```bash
curl -fsSL https://raw.githubusercontent.com/ZoNier/arch-installer/main/run.sh | bash
```

The bootstrap script checks the environment, installs missing dependencies from the official repositories, downloads the installer to a temporary directory and starts it. The temporary copy is removed when the installer exits.

## What it can do

- Detect hardware and suggest an installation profile.
- Install a GNOME desktop or a minimal command-line system.
- Configure users, hostname, timezone, locales, keyboard layouts and NetworkManager.
- Install the selected kernel, CPU microcode, firmware and graphics drivers.
- Install applications and utilities from the official repositories and AUR.
- Configure systemd-boot.
- Optionally encrypt the system and a separate `/home` disk with LUKS2.

## Installation profiles

| Profile | Intended use |
|---|---|
| AMD Desktop | AMD processor and graphics |
| Intel Desktop | Intel-based desktop |
| AMD_CPU-NVIDIA_GPU | AMD processor with NVIDIA graphics |
| Intel_CPU-NVIDIA_GPU | Intel processor with NVIDIA graphics |
| Laptop | Laptop hardware |
| VM | Virtual machine |
| Minimal/CLI | Minimal system without GNOME |

The installer detects hardware and recommends a profile. You can review the selection before starting the installation.

## Disk layout and filesystems

The guided installer works with **whole disks**, not individual partitions.

- Select one system disk. It receives a 1 GiB EFI System Partition mounted at `/boot` and a root partition using the remaining space.
- You can optionally select a separate disk for `/home` or additional data storage.
- The supported filesystems are **ext4** and **Btrfs**.
- **LUKS2 encryption is optional and disabled by default.** When enabled, the root volume and a separate `/home` volume are encrypted. If `/home` is on the root filesystem, it is protected by root encryption.
- The installer configures systemd-boot for UEFI systems.

### Important: disk erasure

Starting installation repartitions and formats every selected disk. Existing data and partitions on those disks will be destroyed.

Before confirming, check the selected disk names and roles carefully and make sure you have a backup. Disks that were not selected are not modified.

## Applications and packages

The package catalog is grouped by category and lets you choose optional applications and system tools. It includes desktop applications, communication clients, development tools, storage and network utilities, virtualization software, fonts and themes.

Packages are installed from the official Arch repositories or AUR, depending on the selected component. AUR packages are built as the target user with `makepkg`; review AUR build files before installing them.

## Controls

The interface is keyboard-driven:

| Key | Action |
|---|---|
| Up / Down | Move through the current list |
| Left / Right | Move between wizard steps |
| Tab | Change focus |
| Space | Toggle an option |
| Enter | Select or confirm |
| Esc | Go back |
| F6 / F7 | Previous / next wizard step |
| F10 | Exit |

During installation, a dedicated progress screen displays the current phase and application log.

## Requirements

- Official Arch Linux ISO
- x86_64 architecture
- UEFI boot
- Root privileges
- Internet connection
- A working terminal

The bootstrap script checks these requirements and installs missing runtime dependencies using `pacman`.

## Development

Clone the repository:

```bash
git clone https://github.com/ZoNier/arch-installer.git
cd arch-installer
```

Install the Python package in editable mode:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

The installer itself must still be run in the supported Arch Linux ISO environment with root privileges. Do not run it on a system containing data you need to keep.

## Current limitations

- UEFI only; legacy BIOS is not supported.
- x86_64 only.
- Secure Boot setup and enrollment are not implemented.
- Existing partitions cannot be preserved or reused.
- Custom partition layouts and RAID/LVM configurations are not supported.
- The available kernel selection is currently limited to `linux-zen`.
- NVIDIA driver selection depends on the detected GPU generation; legacy proprietary AUR drivers are not offered.

## License

See [LICENSE](LICENSE).
