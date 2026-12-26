"""Build the AUR helper and install selected AUR packages in the target system."""
from __future__ import annotations

from pathlib import Path

from .runner import run


def _install_aur_packages(root: str, username: str, helper: str, packages: list[str]) -> list[str]:
    """Build yay as the target user, then install AUR packages through yay."""
    if helper != "yay":
        raise ValueError(f"Unsupported AUR helper: {helper}")
    if not packages:
        return []

    target = Path(root)
    sudoers = target / "etc/sudoers.d/99-arch-installer-aur"
    # /tmp may be a temporary mount in the chroot and is not suitable for
    # work spanning separate arch-chroot invocations. Keep build files under
    # the target user's persistent home directory instead.
    build_parent = f"/home/{username}/.cache/arch-installer/aur"
    build_dir = f"{build_parent}/{helper}"

    try:
        run(["arch-chroot", root, "id", "-u", username])
        run(["arch-chroot", root, "test", "-x", "/usr/bin/sudo"])
        run(["arch-chroot", root, "test", "-x", "/usr/bin/makepkg"])
        run(["arch-chroot", root, "test", "-x", "/usr/bin/git"])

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

        # Confirm the narrowly-scoped sudo rule works before starting a build.
        run([
            "arch-chroot", root, "runuser", "-u", username, "--",
            "sudo", "-n", "/usr/bin/pacman", "--version",
        ])

        # Ensure the actual installation account owns its home and every
        # cache directory used by Go-based AUR packages (including yay).
        # useradd --create-home does not repair ownership if the directory
        # already existed on a separately mounted /home filesystem.
        home = f"/home/{username}"
        run([
            "arch-chroot", root, "install", "-d",
            "-o", username, "-g", username,
            home, f"{home}/.cache", f"{home}/.cache/go-build",
            f"{home}/.cache/arch-installer", build_parent,
        ])
        run(["arch-chroot", root, "chown", f"{username}:{username}", home])
        run(["arch-chroot", root, "chown", "-R", f"{username}:{username}", f"{home}/.cache"])
        run([
            "arch-chroot", root, "runuser", "-u", username, "--",
            "test", "-w", f"{home}/.cache/go-build",
        ])
        run(["arch-chroot", root, "rm", "-rf", build_dir])
        run([
            "arch-chroot", root, "runuser", "-u", username, "--",
            "git", "clone", "--depth", "1",
            f"https://aur.archlinux.org/{helper}.git", build_dir,
        ], stream_output=True)

        # Build and install yay using makepkg's supported non-root workflow.
        # --syncdeps resolves official dependencies; --install invokes the
        # temporary pacman-only sudo permission for the resulting package.
        build_command = f"cd {build_dir} && exec makepkg --syncdeps --install --noconfirm"
        run([
            "arch-chroot", root, "runuser", "-u", username, "--",
            "bash", "-c", build_command,
        ], stream_output=True)

        run([
            "arch-chroot", root, "runuser", "-u", username, "--",
            helper, "--version",
        ])

        # Resolve and install the selected AUR packages in one yay transaction.
        run([
            "arch-chroot", root, "runuser", "-u", username, "--",
            helper, "-S", "--needed", "--noconfirm", *packages,
        ], stream_output=True)

        # Do not report success unless every requested package is installed.
        for package in packages:
            run(["arch-chroot", root, "pacman", "-Q", package])
    except Exception as exc:
        raise RuntimeError(
            f"AUR installation failed ({helper}): {exc}"
        ) from exc
    finally:
        sudoers.unlink(missing_ok=True)
        run(["arch-chroot", root, "rm", "-rf", build_parent], check=False)
        run(["arch-chroot", root, "visudo", "--check"], check=False)

    return []
