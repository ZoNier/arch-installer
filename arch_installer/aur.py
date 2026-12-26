"""Non-root AUR helper build and package installation."""
from __future__ import annotations

from pathlib import Path

from .runner import run


def _install_aur_packages(root: str, username: str, helper: str, packages: list[str]) -> list[str]:
    """Build and install an AUR helper without relying on an interactive TTY."""
    warnings: list[str] = []
    target = Path(root)
    sudoers = target / "etc/sudoers.d/99-arch-installer-aur"
    build_parent = "/tmp/arch-installer-aur"
    build_dir = f"{build_parent}/{helper}"
    sudoers.write_text(
        f"Defaults:{username} !authenticate\n"
        f"{username} ALL=(root) NOPASSWD: /usr/bin/pacman\n",
        encoding="utf-8",
    )
    sudoers.chmod(0o440)
    try:
        run(["arch-chroot", root, "visudo", "--check", "--file", "/etc/sudoers.d/99-arch-installer-aur"])
        run(["arch-chroot", root, "install", "-d", "-o", username, "-g", username, build_parent])
        run([
            "arch-chroot", root, "runuser", "-u", username, "--", "git", "clone",
            "--depth", "1", f"https://aur.archlinux.org/{helper}.git", build_dir,
        ], stream_output=True)

        # makepkg builds as the unprivileged target user. -s may use the
        # temporary pacman-only sudoers rule to install declared dependencies.
        build_script = target / build_parent.lstrip("/") / "build_helper.py"
        build_script.write_text(
            "import os\n"
            f"os.chdir({build_dir!r})\n"
            "os.execvp('makepkg', ['makepkg', '-s', '--noconfirm'])\n",
            encoding="utf-8",
        )
        run([
            "arch-chroot", root, "runuser", "-u", username, "--",
            "python", f"{build_parent}/build_helper.py",
        ], stream_output=True)

        # Install the built helper package as root; makepkg -si is deliberately
        # avoided because its sudo/TTY handoff is unreliable inside arch-chroot.
        package_dir = target / build_dir.lstrip("/")
        archives = sorted(
            path for path in package_dir.glob(f"{helper}-*.pkg.tar.*")
            if "-debug-" not in path.name
        )
        if len(archives) != 1:
            raise RuntimeError(
                f"Expected exactly one built {helper} package, found {len(archives)}."
            )
        run(["arch-chroot", root, "pacman", "-U", "--noconfirm",
             f"{build_dir}/{archives[0].name}"], stream_output=True)

        for package in packages:
            result = run(
                ["arch-chroot", root, "runuser", "-u", username, "--",
                 helper, "-S", "--needed", "--noconfirm", package],
                check=False, stream_output=True,
            )
            if result.returncode:
                warnings.append(
                    f"AUR package installation failed for {package}: "
                    f"{(result.stderr or result.stdout or '').strip()}"
                )
        if warnings:
            failed = "; ".join(warnings)
            raise RuntimeError(f"Selected AUR packages were not all installed: {failed}")
    except Exception as exc:
        raise RuntimeError(
            f"Required AUR setup failed ({helper}); installation cannot be considered complete: {exc}"
        ) from exc
    finally:
        sudoers.unlink(missing_ok=True)
        run(["arch-chroot", root, "rm", "-rf", build_parent], check=False)
        run(["arch-chroot", root, "visudo", "--check"], check=False)
    return warnings
