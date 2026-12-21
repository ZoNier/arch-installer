# Arch Linux Installer

Python/Textual installer for the official Arch Linux ISO on **x86_64 + UEFI**.

## Run from the official ISO

Clone the repository, enter it, and start the launcher as root:

```bash
git clone https://github.com/ZoNier/arch-installer.git
cd arch-installer
python arch-installer.py
```

The launcher installs `python` and `python-textual` from the official Arch repositories if Textual is missing, and `pciutils` if `lspci` is unavailable. No global `pip` installation is used.

## Current workflow

- Tabbed Textual workflow: Overview, Profile, Storage, System, Components and final Summary/Confirmation.
- Hardware inventory and automatic profile suggestion: AMD Desktop, Intel Desktop, hybrid AMD/Intel + NVIDIA, Laptop, VM, Minimal/CLI.
- Select one system disk and optionally one separate `/home` disk plus additional `/data/<name>` disks.
- GPT layout: 1 GiB EFI System Partition mounted at `/boot`; remaining system-disk space becomes root.
- ext4 (default) or Btrfs for root and additional disks.
- One explicit destructive action: **Erase selected disks and install**. Every disk assigned a role is erased; unselected disks are not modified.
- Install base Arch, selected kernel, CPU microcode, detected GPU drivers, systemd-boot, user/sudo, locale, timezone, keyboard layouts, NetworkManager and time synchronization.
- Desktop profiles install GNOME, GDM and PipeWire; Minimal/CLI does not install GNOME.
- Optional packages are organized by category. Enabling Virtualization preselects GNOME Boxes; Virtual Machine Manager and Cockpit Machines are alternatives.
- Only explicitly selected AUR components are built using the selected `paru` or `yay` helper as the target user.
- Optional package/service failures are reported as warnings; critical package and live-ISO checks happen before disk erasure.

## Storage safety

Before partitioning, the installer rechecks device path and stable identity, mounted filesystems, active swap, selected roles and minimum disk capacity. It refuses to continue if any selected device is mounted or cannot be identified.

The selected system disk must have at least 20 GiB for desktop profiles or 8 GiB for Minimal/CLI. Separate home/data disks must have at least 1 GiB.

**All data on selected disks is permanently destroyed.** Back up anything important and verify the role shown beside every disk before pressing the install button.

## Development and tests

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
pytest -q
```

GitHub Actions runs Python compilation and the test suite on pushes and pull requests.

## Current limitations

- UEFI/GPT only; legacy BIOS is not supported.
- No LUKS encryption, RAID, LVM or custom partition layouts.
- NVIDIA Turing-and-newer GPUs use the current open kernel-module driver by default. The optional AUR 580xx component supports Volta/Pascal/Maxwell and can be selected as an alternative on supported Turing/Ampere/Ada GPUs. Kepler and Blackwell are not supported by this component; older/unknown GPUs use Nouveau/Mesa by default.
- AUR packages are opt-in and execute their PKGBUILD build logic as the target user. Review AUR package sources before selecting them.
- A complete install has not yet been validated in a real UEFI virtual machine or on physical hardware. Do not treat CI unit tests as proof of a successful end-to-end installation.
