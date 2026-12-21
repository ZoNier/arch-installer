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

command -v pacman >/dev/null 2>&1 || die "pacman не знайдено. Запустіть скрипт з офіційного Arch Linux ISO."
[[ $EUID -eq 0 ]] || die "Потрібні права root. Запустіть команду через sudo або від root."
[[ -f /etc/arch-release ]] || die "Скрипт призначений для офіційного Arch Linux ISO."
[[ "$(uname -m)" == "x86_64" ]] || die "Підтримується лише архітектура x86_64."
[[ -d /sys/firmware/efi ]] || die "Система завантажена не в UEFI-режимі. Перезавантажте ISO в UEFI."

command -v git >/dev/null 2>&1 || {
    log "Встановлення Git та залежностей інсталятора з офіційних репозиторіїв Arch..."
    pacman -Sy --needed --noconfirm git python python-textual pciutils ||
        die "Не вдалося встановити залежності через pacman."
}

# Переконаємося, що всі runtime-залежності присутні, навіть якщо Git уже був встановлений.
missing=()
command -v git >/dev/null 2>&1 || missing+=(git)
command -v python >/dev/null 2>&1 || missing+=(python)
python -c 'import textual' >/dev/null 2>&1 || missing+=(python-textual)
command -v lspci >/dev/null 2>&1 || missing+=(pciutils)

if (("${#missing[@]}" > 0)); then
    log "Встановлення відсутніх пакетів: ${missing[*]}"
    pacman -Sy --needed --noconfirm "${missing[@]}" ||
        die "Не вдалося встановити залежності через pacman."
fi

tmp_dir="$(mktemp -d -t arch-installer.XXXXXXXX)" ||
    die "Не вдалося створити тимчасовий каталог."
cleanup() {
    rm -rf -- "$tmp_dir"
}
trap cleanup EXIT

log "Завантаження Arch Installer з GitHub..."
git clone --depth 1 --branch "$REPO_BRANCH" "$REPO_URL" "$tmp_dir/arch-installer" ||
    die "Не вдалося клонувати репозиторій. Перевірте підключення до інтернету."

cd "$tmp_dir/arch-installer"

# curl | bash feeds the script through stdin. Textual needs the real terminal
# device for raw keyboard input and screen control.
[[ -r /dev/tty && -w /dev/tty ]] ||
    die "Інтерактивний термінал не знайдено. Запустіть скрипт з відкритого TTY."

log "Запуск інсталятора..."
python arch-installer.py </dev/tty >/dev/tty 2>&1
