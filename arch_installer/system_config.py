"""Target system desktop, keyboard, modem and memory configuration."""
from __future__ import annotations

from pathlib import Path

from .models import InstallPlan
from .runner import run
from .system_utils import _write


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
