"""Non-root AUR helper build and package installation."""
from __future__ import annotations

from pathlib import Path

from .runner import run


def _install_aur_packages(root: str, username: str, helper: str, packages: list[str]) -> list[str]:
    """Build yay and install selected AUR packages entirely inside the target chroot."""
    if helper != "yay":
        raise ValueError(f"Unsupported AUR helper: {helper}")
    if not packages:
        return []

    target = Path(root)
    sudoers = target / "etc/sudoers.d/99-arch-installer-aur"
    build_parent = "/var/tmp/arch-installer"
    build_dir = f"{build_parent}/{helper}"
    warnings: list[str] = []

    try:
        # makepkg must run as an ordinary user. Permit that user to invoke only
        # pacman without a password while makepkg/yay install their packages.
        sudoers.write_text(
            f"Defaults:{username} !authenticate\n"
            f"{username} ALL=(root) NOPASSWD: /usr/bin/pacman\n",
            encoding="utf-8",
        )
        sudoers.chmod(0o440)
        run([
            "arch-chroot", root, "visudo", "--check", "--file",
            "/etc/sudoers.d/99-arch-installer-aur",
        ])

        # All paths are interpreted inside the target root. Do not inspect
        # /mnt/... from the live host: arch-chroot owns the build filesystem.
        run([
            "arch-chroot", root, "install", "-d",
            "-o", username, "-g", username, build_parent,
        ])
        run([
            "arch-chroot", root, "runuser", "--login", "--user", username, "--",
            "git", "clone", "--depth", "1",
            f"https://aur.archlinux.org/{helper}.git", build_dir,
        ], stream_output=True)

        # makepkg runs unprivileged and installs the resulting yay package
        # through the narrowly-scoped temporary sudoers rule.
        build_command = f"cd {build_dir} && exec makepkg --syncdeps --install --noconfirm"
        run([
            "arch-chroot", root, "runuser", "--login", "--user", username, "--",
            "bash", "-c", build_command,
        ], stream_output=True)

        # Install all selected AUR packages in one resolver transaction.
        # This avoids repeated dependency resolution and partial package sets.
        result = run(
            [
                "arch-chroot", root, "runuser", "--login", "--user", username, "--",
                helper, "-S", "--needed", "--noconfirm", *packages,
            ],
            check=False,
            stream_output=True,
        )
        if result.returncode:
            detail = (result.stderr or result.stdout or "").strip()
            raise RuntimeError(
                "AUR package transaction failed: "
                f"{detail or 'command returned a non-zero exit status'}"
            )
    except Exception as exc:
        raise RuntimeError(
            f"Required AUR setup failed ({helper}); installation cannot be considered complete: {exc}"
        ) from exc
    finally:
        sudoers.unlink(missing_ok=True)
        run(["arch-chroot", root, "rm", "-rf", build_parent], check=False)
        run(["arch-chroot", root, "visudo", "--check"], check=False)

    return warnings
