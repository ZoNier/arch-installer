# Arch Linux Installer

Python/Urwid installer for the official Arch Linux ISO on **x86_64 + UEFI**.

## Run from the official ISO

The easiest way is to download and run the bootstrap script in one command:

```bash
curl -fsSL https://raw.githubusercontent.com/ZoNier/arch-installer/main/run.sh | bash
```

Run it as root from the official Arch Linux ISO booted in UEFI mode. The script checks the environment, installs missing dependencies (`git`, `python`, `python-urwid`, `pciutils`) from the official Arch repositories, clones this repository into a temporary directory, and starts the installer. The temporary checkout is removed when the installer exits. No global `pip` installation is used.

For manual development or inspection, clone the repository and run `python arch-installer.py` from its directory.

## Current workflow

- Keyboard-driven six-step wizard with a persistent Modern minimal TUI: graphite surfaces, restrained accent colors, clear control focus and compact navigation. One content screen is shown at a time; Up/Down navigate lists, Left/Right switch wizard steps (F6/F7 are aliases), Tab changes focus, Space toggles options, Enter selects, Esc goes back and F10 exits. No tabs or hidden navigation paths. Starting installation switches to a dedicated progress screen with a live application log, phase-based percentage indicator and a single-run guard; the configuration menu is hidden while installation is active.
- Hardware inventory and automatic profile suggestion: AMD System, Intel System, AMD System with NVIDIA Graphics, Intel System with NVIDIA Graphics, Laptop, Virtual Machine, Minimal Installation (CLI).
- Guided storage mode selects one whole system disk and optionally a second whole disk for `/home`. The system disk receives a 1 GiB EFI partition and a root partition using the remaining space; the optional home disk receives one partition spanning the disk. Both selected disks are repartitioned and formatted. Existing partitions are not preserved in Guided mode.
- GPT layout: 1 GiB EFI System Partition mounted at `/boot`; remaining system-disk space becomes root. If a separate `/home` disk is selected, it receives one Linux partition spanning the disk and is mounted at `/home`.
- ext4 (default) or Btrfs for root and additional disks. LUKS2 encryption is optional and disabled by default; enable it in the storage step when required. When enabled, root and an optional separate `/home` disk are encrypted. The passphrase is requested separately, used only in memory/stdin, and never saved in the installation plan or logs. When `/home` stays on the system disk, it is protected by root encryption.
- One explicit destructive action: **Erase selected disks and install**. The system disk and optional separate `/home` disk are both fully repartitioned; unselected disks are not modified.
- Install in separate pacstrap transactions: base system; selected kernel, CPU microcode, hardware-specific firmware and GPU drivers; GNOME/audio; then selected applications. This keeps the initial package transaction small and makes progress reflect completed installation phases. Firmware is selected from detected CPU/GPU and PCI network-controller vendors instead of installing the `linux-firmware` meta package with every vendor bundle. The installer configures systemd-boot, user/sudo, locale, timezone, keyboard layouts, NetworkManager, time synchronization and zram swap (`zram-generator`, zstd; up to half RAM capped at 8 GiB). No disk-backed swap partition is created. Progress percentages advance at the boundaries of real installation phases rather than pretending to measure downloaded bytes.
- Desktop profiles install GNOME, GDM, PipeWire, Plymouth, GNOME Disks, GNOME Connections, Papirus-Dark, Qogir cursor, Adw GTK dark theme and Sublime Text 4. Plymouth profiles use quiet kernel/systemd/udev output, hide the systemd-boot menu delay and suppress the text cursor; diagnostic logs remain available through the journal. GNOME dark appearance and installed themes are selected as system-wide defaults for the first login. Desktop profiles also include NTFS, XFS, Btrfs, F2FS, UDF, FAT and exFAT filesystem tools, plus Vulkan tools (`vulkan-tools`/`vulkaninfo`) for WebGPU/Vulkan diagnostics. Vulkan drivers are selected from detected GPUs: Intel (`vulkan-intel`), AMD (`vulkan-radeon`), NVIDIA proprietary (`nvidia-utils`, or the automatically selected Nouveau fallback on unsupported generations), and Virtio-GPU (`vulkan-virtio`). The Vulkan loader is pulled in through package dependencies. Minimal/CLI and Virtual Machine profiles do not install GNOME, Plymouth, desktop theme packages or desktop filesystem utilities.
- Optional packages are organized by category. Enabling Virtualization preselects GNOME Boxes; Virtual Machine Manager and Cockpit Machines are alternatives. When ModemManager is selected, the installer links every packaged FCC unlock script from `/usr/share/ModemManager/fcc-unlock.available.d/` into `/etc/ModemManager/fcc-unlock.d/` so supported LTE/5G modems can run their vendor unlock sequence automatically.
- AUR components are built as the target user. The `yay` helper is built with `makepkg` and installed separately through pacman, avoiding an interactive `makepkg -si` sudo handoff inside `arch-chroot`.
- Optional package/service failures are reported as warnings; critical package and live-ISO checks happen before disk erasure. The installation screen streams `pacstrap`, AUR build/install and initramfs output into the live log; routine package metadata probes are batched and kept out of the log.

## Storage safety

Before partitioning, the installer rechecks the selected internal disk path and hardware identity (WWN/serial, or a model/size/transport fingerprint), mounted filesystems, active swap, read-only state, active device-mapper holders and minimum disk capacity. Removable USB media and virtual zram/loop devices are excluded from disk selection. It refuses to continue if any selected device is mounted, in active use or cannot be identified.

The selected system disk must have at least 20 GiB for desktop profiles or 8 GiB for Minimal/CLI and Virtual Machine profiles. The installer creates a 1 GiB EFI partition and assigns the remaining space to the root partition. The Guided interface supports an optional separate whole-disk `/home`, but does not support preserving existing partitions, selecting individual partitions, custom partition layouts or percentage-based sizing.

**All data on selected disks is permanently destroyed.** Back up anything important and verify the role shown beside every disk before pressing the install button.

## Development and tests

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
pytest -q
```

Keyboard settings are written directly into the target system configuration; the installer does not call `localectl --root`, which is not supported by the live ISO's localectl. GitHub Actions runs Python compilation and the test suite on pushes and pull requests. The component selector uses native Urwid focus navigation and Space to toggle checkboxes.

## Current limitations

- UEFI/GPT only; legacy BIOS is not supported. Secure Boot must be disabled because signed boot-chain enrollment is not implemented.
- No RAID, LVM, partition reuse/preservation, or custom partition layouts yet. LUKS2 is supported for the root volume and optional separate `/home` volume.
- The installer currently uses the `linux-zen` kernel. NVIDIA Turing-and-newer GPUs use the current open kernel-module driver by default. Older or unsupported NVIDIA generations use Nouveau/Mesa; legacy proprietary AUR drivers are intentionally not offered.
- Selected AUR packages (including the default Sublime Text and Qogir cursor components on desktop profiles) execute their PKGBUILD build logic as the target user. Review AUR package sources before installing.
- A successful non-encrypted installation has been verified on physical laptop hardware. The new LUKS2 installation path still requires a complete UEFI VM/physical test, including a reboot and separate-home unlock. CI unit tests are not proof of end-to-end encrypted boot.
