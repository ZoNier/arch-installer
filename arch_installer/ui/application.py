"""Urwid application; all destructive work is delegated to existing domain modules."""
from __future__ import annotations

import logging
import os
import queue
import signal
import threading
from pathlib import Path

import urwid

from ..hardware import inventory, suggest_profile
from ..models import DiskSelection, InstallPlan
from ..planner import load_catalog, default_components, resolve_packages
from .navigation import PAGES
from .installation import InstallationMixin
from .screens import ScreenMixin

RUN_DIR = Path("/run/arch-installer")
PLAN_PATH = RUN_DIR / "plan.json"
LOG_PATH = RUN_DIR / "installer.log"


class InstallerApplication(ScreenMixin, InstallationMixin):
    def __init__(self):
        self.hw = inventory()
        self.catalog = load_catalog()
        self.profile = suggest_profile(self.hw)
        self.disk_choices: list[DiskSelection] = []
        self.disk_index = 0
        self.page = "overview"
        self._encrypt = False
        self.form = {
            "hostname": "archlinux", "username": "user", "filesystem": "ext4",
            "aur": "yay", "password": "", "password_confirm": "",
            "luks": "", "luks_confirm": "",
        }
        self.component_values = {
            item["id"]: item["id"] in set(default_components(self.profile, self.catalog))
            for item in self.catalog["components"]
        }
        self.vm_enabled = True
        self.vm_frontend = "vm-boxes"
        self.widgets = {}
        self.disk_rows = []
        self.messages: queue.Queue[tuple[str, object]] = queue.Queue()
        self.install_started = False
        self.install_active = False
        self.install_done = False
        self.user_password = ""
        self.luks_passphrase = ""
        self.progress_value = 0
        self.log_walker = urwid.SimpleFocusListWalker([])
        self._build_root()

    def run(self):
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(filename=LOG_PATH, level=logging.INFO,
                            format="%(asctime)s %(levelname)s %(message)s")
        if os.geteuid() != 0:
            raise SystemExit("Run the installer as root from the official Arch Linux ISO.")
        if not Path("/etc/arch-release").is_file():
            raise SystemExit("Run the installer from the official Arch Linux ISO.")
        if not Path("/sys/firmware/efi").is_dir():
            raise SystemExit("UEFI boot is required. Reboot the official Arch Linux ISO in UEFI mode.")
        if os.uname().machine != "x86_64":
            raise SystemExit("Only x86_64 is supported.")
        previous_sigint = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, self._handle_sigint)
        try:
            self.loop.run()
        finally:
            signal.signal(signal.SIGINT, previous_sigint)

    def _handle_sigint(self, signum, frame):
        """Exit cleanly on Ctrl+C, but never abandon an active installation."""
        if self.install_active:
            self._show_interrupt_ignored()
            return
        raise urwid.ExitMainLoop()

    def _show_interrupt_ignored(self):
        message = "Ctrl+C ignored: installation is still running. Wait for it to finish."
        status = getattr(self, "status", None)
        if status is not None:
            status.set_text(message)
        if hasattr(self, "log_walker"):
            self._append_log(message)
        if hasattr(self, "loop"):
            self.loop.draw_screen()

    def _capture(self):
        for key in ("hostname", "username", "password", "password_confirm", "luks", "luks_confirm"):
            widget = self.widgets.get(key)
            if isinstance(widget, urwid.Edit):
                self.form[key] = widget.edit_text
        for key in ("filesystem", "btrfs", "yay", "no_aur"):
            widget = self.widgets.get(key)
            if isinstance(widget, urwid.RadioButton) and widget.state:
                self.form["filesystem"] = "btrfs" if key == "btrfs" else "ext4" if key == "filesystem" else self.form.get("filesystem", "ext4")
                if key in ("yay", "no_aur"):
                    self.form["aur"] = {"yay": "yay", "no_aur": "none"}[key]
        if "encryption" in self.widgets:
            self._encrypt = self.widgets["encryption"].state
        if "vm_enabled" in self.widgets:
            self.vm_enabled = self.widgets["vm_enabled"].state
        for cid, widget in getattr(self, "component_widgets", {}).items():
            self.component_values[cid] = widget.state
        for key in ("vm_frontend", "vm_manager", "vm_cockpit"):
            widget = self.widgets.get(key)
            if isinstance(widget, urwid.RadioButton) and widget.state:
                self.vm_frontend = {"vm_frontend": "vm-boxes", "vm_manager": "vm-manager", "vm_cockpit": "vm-cockpit"}[key]

    def _build_plan(self):
        self._capture()
        components = self._selected_components()
        packages, errors = resolve_packages(components, self.catalog)
        helper = self.form["aur"] if self.form["aur"] == "yay" else None
        plan = InstallPlan(
            profile=self.profile, disks=list(self.disk_choices),
            hostname=self.form["hostname"].strip(), username=self.form["username"].strip(),
            kernel="linux-zen", filesystem=self.form["filesystem"],
            encryption_enabled=self._encrypt, components=components,
            packages=packages, aur_helper=helper,
        )
        errors.extend(plan.validate())
        selected_aur = [
            item["name"] for item in self.catalog["components"]
            if item["id"] in components and item.get("source") == "aur"
        ]
        if selected_aur and helper is None:
            errors.append(
                "AUR helper is disabled, but these AUR components are selected: "
                + ", ".join(selected_aur)
                + ". Enable yay or deselect those components."
            )
        return plan, errors

    def _save_plan(self, button=None):
        plan, errors = self._build_plan()
        if errors:
            self._notice("\n".join(errors))
            return
        plan.save(PLAN_PATH)
        self._notice(f"Plan saved to {PLAN_PATH}")

    def _start_install(self, button=None):
        if self.install_started:
            self._notice("Installation has already been started in this session.")
            return
        plan, errors = self._build_plan()
        password, confirmation = self.form["password"], self.form["password_confirm"]
        if not password or password != confirmation or any(c in password for c in "\r\n\0"):
            self._notice("User password is missing, invalid or does not match.")
            return
        luks, luks_confirm = self.form["luks"], self.form["luks_confirm"]
        if plan.encryption_enabled and (len(luks) < 8 or luks != luks_confirm or any(c in luks for c in "\r\n\0")):
            self._notice("LUKS2 passphrase must match and contain at least 8 characters.")
            return
        if errors:
            self._notice("\n".join(errors))
            return
        plan.save(PLAN_PATH)
        self.install_started = self.install_active = True
        self.user_password = password
        self.luks_passphrase = luks if plan.encryption_enabled else ""
        for key in ("password", "password_confirm", "luks", "luks_confirm"):
            self.form[key] = ""
        self.workspace.original_widget = self._install_screen()
        self.loop.set_alarm_in(0.2, self._poll_messages)
        threading.Thread(target=self._installation_worker, args=(plan,), daemon=True).start()

    def _notice(self, message):
        previous = self.loop.widget
        box = urwid.LineBox(urwid.Filler(urwid.Text(message, align="center"), valign="middle"))
        self.loop.widget = urwid.Overlay(box, previous, align="center", width=("relative", 70),
                                         valign="middle", height=("relative", 35), min_width=30, min_height=7)
        def dismiss(key):
            if key in ("enter", "esc", " "):
                self.loop.widget = previous
                self.loop.unhandled_input = self._unhandled
                return
            return key
        self.loop.unhandled_input = dismiss

    def _refresh(self):
        if self.install_active:
            return
        self._capture()

        # Keep the current list position when rebuilding a page after a
        # conditional option is toggled (for example Virtualization).
        old_page = self.workspace.original_widget
        focus_position = None
        if isinstance(old_page, urwid.Frame) and isinstance(old_page.body, urwid.ListBox):
            _, focus_position = old_page.body.get_focus()

        new_page = self._build_page()
        if focus_position is not None and isinstance(new_page, urwid.Frame):
            body = new_page.body
            if isinstance(body, urwid.ListBox) and len(body.body):
                body.set_focus(min(focus_position, len(body.body) - 1))

        self.workspace.original_widget = new_page
        self.loop.draw_screen()

    def _change_page(self, delta):
        keys = [x[0] for x in PAGES]
        self._capture()
        self.page = keys[(keys.index(self.page) + delta) % len(keys)]
        self._refresh()

    def _unhandled(self, key):
        if key in ("ctrl c", "ctrl C"):
            if self.install_active:
                self._show_interrupt_ignored()
                return
            raise urwid.ExitMainLoop()
        if key == "esc":
            if self.install_active:
                return
            if self.page == "overview":
                raise urwid.ExitMainLoop()
            self._change_page(-1)
        elif key == "f10":
            if not self.install_active:
                raise urwid.ExitMainLoop()
        elif key in ("left", "right"):
            self._change_page(-1 if key == "left" else 1)
        elif key == "f6":
            self._change_page(-1)
        elif key == "f7":
            self._change_page(1)
        elif key == "f5":
            self.hw = inventory()
            self._refresh()

