"""Non-root AUR helper build and package installation."""
from __future__ import annotations

from pathlib import Path

from .runner import run


def _install_aur_packages(root: str, username: str, helper: str, packages: list[str]) -> list[str]:
    """Build and install an AUR helper as the target user without a helper script."""
    if helper != "yay":
        raise ValueError(f"Unsupported AUR helper: {helper}")

    warnings: list[str] = []
    target = Path(root)
    sudoers = target / "etc/sudoers.d/99-arch-installer-aur"
    build_parent = "/tmp/arch-installer-aur"
    build_dir = f"{build_parent}/{helper}"
    host_build_dir = target / build_dir.lstrip("/")

    try:
        # makepkg and yay must run unprivileged. Temporarily permit only pacman
        # through sudo so dependency installation works inside arch-chroot.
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

        run([
            "arch-chroot", root, "install", "-d",
            "-o", username, "-g", username, build_parent,
        ])
        run([
            "arch-chroot", root, "runuser", "-u", username, "--",
            "git", "clone", "--depth", "1",
            f"https://aur.archlinux.org/{helper}.git", build_dir,
        ], stream_output=True)

        # Set cwd on the host before arch-chroot starts. The working directory
        # remains the cloned directory after arch-chroot enters the target root.
        if not host_build_dir.is_dir():
            raise RuntimeError(f"AUR build directory was not created: {host_build_dir}")
        run([
            "arch-chroot", root, "runuser", "-u", username, "--",
            "makepkg", "--syncdeps", "--noconfirm",
        ], cwd=str(host_build_dir), stream_output=True)

        # Install the helper package as root; avoid makepkg -si and its
        # interactive sudo/TTY handoff inside arch-chroot.
        archives = sorted(
            path for path in host_build_dir.glob(f"{helper}-*.pkg.tar.*")
            if "-debug-" not in path.name
        )
        if len(archives) != 1:
            raise RuntimeError(
                f"Expected exactly one built {helper} package, found {len(archives)}."
            )
        run([
            "arch-chroot", root, "pacman", "-U", "--noconfirm",
            f"{build_dir}/{archives[0].name}",
        ], stream_output=True)

        for package in packages:
            result = run(
                [
                    "arch-chroot", root, "runuser", "-u", username, "--",
                    helper, "-S", "--needed", "--noconfirm", package,
                ],
                check=False,
                stream_output=True,
            )
            if result.returncode:
                detail = (result.stderr or result.stdout or "").strip()
                warnings.append(
                    f"AUR package installation failed for {package}: "
                    f"{detail or 'command returned a non-zero exit status'}"
                )
        if warnings:
            raise RuntimeError(
                "Selected AUR packages were not all installed: " + "; ".join(warnings)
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
