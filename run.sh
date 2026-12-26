#!/usr/bin/env bash
#
# Bootstrap Arch Installer from the official Arch Linux ISO.
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/ZoNier/arch-installer/main/run.sh | bash
#
set -Eeuo pipefail

readonly REPO_URL="https://github.com/ZoNier/arch-installer.git"
readonly REPO_BRANCH="main"

log() {
    printf '\n[arch-installer] %s\n' "$*"
}

die() {
    printf '\n[arch-installer] ERROR: %s\n' "$*" >&2
    exit 1
}

command -v pacman >/dev/null 2>&1 || die "pacman was not found. Run this script from the official Arch Linux ISO."
[[ $EUID -eq 0 ]] || die "Root privileges are required. Run this command as root or through sudo."
[[ -f /etc/arch-release ]] || die "This script is intended to run from the official Arch Linux ISO."
[[ "$(uname -m)" == "x86_64" ]] || die "Only the x86_64 architecture is supported."
[[ -d /sys/firmware/efi ]] || die "The system was not booted in UEFI mode. Reboot the ISO in UEFI mode."

command -v git >/dev/null 2>&1 || {
    log "Installing Git and installer dependencies from the official Arch repositories..."
    pacman -Sy --needed --noconfirm git python python-urwid pciutils ||
        die "Failed to install dependencies with pacman."
}

# Ensure all runtime dependencies are present, even if Git is already installed.
missing=()
command -v git >/dev/null 2>&1 || missing+=(git)
command -v python >/dev/null 2>&1 || missing+=(python)
python -c 'import urwid' >/dev/null 2>&1 || missing+=(python-urwid)
command -v lspci >/dev/null 2>&1 || missing+=(pciutils)

if (("${#missing[@]}" > 0)); then
    log "Installing missing packages: ${missing[*]}"
    pacman -Sy --needed --noconfirm "${missing[@]}" ||
        die "Failed to install dependencies with pacman."
fi

tmp_dir="$(mktemp -d -t arch-installer.XXXXXXXX)" ||
    die "Failed to create a temporary directory."
cleanup() {
    rm -rf -- "$tmp_dir"
}
trap cleanup EXIT

log "Cloning Arch Installer from GitHub..."
git clone --depth 1 --branch "$REPO_BRANCH" "$REPO_URL" "$tmp_dir/arch-installer" ||
    die "Failed to clone the repository. Check your internet connection."

cd "$tmp_dir/arch-installer"

# curl | bash feeds the script through stdin. Urwid needs the real terminal
# device for raw keyboard input and screen control.
[[ -r /dev/tty && -w /dev/tty ]] ||
    die "No interactive terminal found. Run the script from an open TTY."

log "Starting the installer..."
python arch-installer.py </dev/tty >/dev/tty 2>&1
