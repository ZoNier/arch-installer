# Arch Linux Installer

Python/Textual installer for the official Arch Linux ISO on **x86_64 + UEFI**.

## Run from the official ISO

The easiest way is to download and run the bootstrap script in one command:

```bash
curl -fsSL https://raw.githubusercontent.com/ZoNier/arch-installer/main/run.sh | bash
```

Run it as root from the official Arch Linux ISO booted in UEFI mode. The script checks the environment, installs missing dependencies (`git`, `python`, `python-textual`, `pciutils`) from the official Arch repositories, clones this repository into a temporary directory, and starts the installer. The temporary checkout is removed when the installer exits. No global `pip` installation is used.

For manual development or inspection, clone the repository and run `python arch-installer.py` from its directory.

## Current workflow

- Keyboard-driven six-step wizard with a persistent Developer/Modern visual system: graphite surfaces, blue/cyan accents, numbered navigation, contextual step header and high-contrast status colors. One content screen is shown at a time; arrow-key navigation, Space to toggle checkbox options, Enter to select, Esc to go back and F10 to exit. No tabs or hidden navigation paths. Starting installation switches to a dedicated progress screen with a live application log, phase-based percentage indicator and a single-run guard; the configuration menu is hidden while installation is active.
- Hardware inventory and automatic profile suggestion: AMD Desktop, Intel Desktop, hybrid AMD/Intel + NVIDIA, Laptop, VM, Minimal/CLI.
- Select one system disk and optionally one separate `/home` disk plus additional `/data/<name>` disks.
- GPT layout: 1 GiB EFI System Partition mounted at `/boot`; remaining system-disk space becomes root.
- ext4 (default) or Btrfs for root and additional disks. LUKS2 encryption is enabled by default for root and an optional separate `/home` disk; the encryption passphrase is requested separately, used only in memory/stdin, and never saved in the installation plan or logs. When `/home` stays on the system disk, it is protected by root encryption.
- One explicit destructive action: **Erase selected disks and install**. Every disk assigned a role is erased; unselected disks are not modified.
- Install in separate pacstrap transactions: base system; selected kernel, CPU microcode, hardware-specific firmware and GPU drivers; GNOME/audio; then selected applications. This keeps the initial package transaction small and makes progress reflect completed installation phases. Firmware is selected from detected CPU/GPU and PCI network-controller vendors instead of installing the `linux-firmware` meta package with every vendor bundle. The installer configures systemd-boot, user/sudo, locale, timezone, keyboard layouts, NetworkManager, time synchronization and zram swap (`zram-generator`, zstd; up to half RAM capped at 8 GiB). No disk-backed swap partition is created. Progress percentages advance at the boundaries of real installation phases rather than pretending to measure downloaded bytes.
- Desktop profiles install GNOME, GDM, PipeWire, Plymouth, GNOME Disks, GNOME Connections, Papirus-Dark, Qogir cursor, Adw GTK dark theme and Sublime Text 4. Plymouth profiles use quiet kernel/systemd/udev output, hide the systemd-boot menu delay and suppress the text cursor; diagnostic logs remain available through the journal. GNOME dark appearance and installed themes are selected as system-wide defaults for the first login. Desktop profiles also include NTFS, XFS, Btrfs, F2FS, UDF, FAT and exFAT filesystem tools, plus Vulkan tools (`vulkan-tools`/`vulkaninfo`) for WebGPU/Vulkan diagnostics. Vulkan drivers are selected from detected GPUs: Intel (`vulkan-intel`), AMD (`vulkan-radeon`), NVIDIA proprietary (`nvidia-utils`, or the selected 580xx AUR userspace), and Virtio-GPU (`vulkan-virtio`). The Vulkan loader is pulled in through package dependencies. Minimal/CLI does not install desktop Vulkan diagnostics. Minimal/CLI excludes GNOME, Plymouth, desktop theme packages and desktop filesystem utilities.
- Optional packages are organized by category. Enabling Virtualization preselects GNOME Boxes; Virtual Machine Manager and Cockpit Machines are alternatives. When ModemManager is selected, the installer links every packaged FCC unlock script from `/usr/share/ModemManager/fcc-unlock.available.d/` into `/etc/ModemManager/fcc-unlock.d/` so supported LTE/5G modems can run their vendor unlock sequence automatically.
- AUR components are built as the target user. The selected `paru` or `yay` helper is built with `makepkg` and installed separately through pacman, avoiding an interactive `makepkg -si` sudo handoff inside `arch-chroot`.
- Optional package/service failures are reported as warnings; critical package and live-ISO checks happen before disk erasure. The installation screen streams `pacstrap`, AUR build/install and initramfs output into the live log; routine package metadata probes are batched and kept out of the log.

## Storage safety

Before partitioning, the installer rechecks device path and hardware identity (WWN/serial, or a model/size/transport fingerprint), mounted filesystems, active swap, read-only state, active device-mapper holders, selected roles and minimum disk capacity. It refuses to continue if any selected device is mounted, in active use or cannot be identified.

The selected system disk must have at least 20 GiB for desktop profiles or 8 GiB for Minimal/CLI. Separate home/data disks must have at least 1 GiB.

**All data on selected disks is permanently destroyed.** Back up anything important and verify the role shown beside every disk before pressing the install button.

## Development and tests

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
pytest -q
```

Keyboard settings are written directly into the target system configuration; the installer does not call `localectl --root`, which is not supported by the live ISO's localectl. GitHub Actions runs Python compilation and the test suite on pushes and pull requests. The component selector supports Space to toggle a checkbox and arrow keys to move between checkbox options.

## Current limitations

- UEFI/GPT only; legacy BIOS is not supported. Secure Boot must be disabled because signed boot-chain enrollment is not implemented.
- No RAID, LVM or custom partition layouts. LUKS2 is supported for the root volume and optional separate home volume; separate data disks remain unencrypted.
- The installer currently uses the `linux-zen` kernel. NVIDIA Turing-and-newer GPUs use the current open kernel-module driver by default. The optional AUR 580xx component supports Volta/Pascal/Maxwell and can be selected as an alternative on supported Turing/Ampere/Ada GPUs. Kepler and Blackwell are not supported by this component; older/unknown GPUs use Nouveau/Mesa by default.
- Selected AUR packages (including the default Sublime Text and Qogir cursor components on desktop profiles) execute their PKGBUILD build logic as the target user. Review AUR package sources before installing.
- A successful non-encrypted installation has been verified on physical laptop hardware. The new LUKS2 installation path still requires a complete UEFI VM/physical test, including a reboot and separate-home unlock. CI unit tests are not proof of end-to-end encrypted boot.
