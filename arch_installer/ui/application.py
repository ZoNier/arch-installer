"""Urwid application; all destructive work is delegated to existing domain modules."""
from __future__ import annotations

import logging
import os
import queue
import threading
from pathlib import Path

import urwid

from ..hardware import inventory, suggest_profile
from ..models import DiskSelection, InstallPlan, PROFILES, FILESYSTEMS
from ..planner import load_catalog, default_components, resolve_packages
from ..storage import StorageTarget, preflight, partition_and_mount
from ..system import install_target, prepare_live_environment
from .navigation import PAGES, DESCRIPTIONS
from .theme import PALETTE, section, muted

RUN_DIR = Path("/run/arch-installer")
PLAN_PATH = RUN_DIR / "plan.json"
LOG_PATH = RUN_DIR / "installer.log"


class InstallerApplication:
    def __init__(self):
        self.hw = inventory()
        self.catalog = load_catalog()
        self.profile = suggest_profile(self.hw)
        self.disk_choices: list[DiskSelection] = []
        self.disk_index = 0
        self.page = "overview"
        self._encrypt = True
        self.form = {
            "hostname": "archlinux", "username": "user", "filesystem": "ext4",
            "aur": "paru", "password": "", "password_confirm": "",
            "luks": "", "luks_confirm": "",
        }
        self.component_values = {
            item["id"]: item["id"] in set(default_components(self.profile, self.catalog))
            for item in self.catalog["components"]
        }
        self.vm_enabled = False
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

    def _build_root(self):
        self.header = urwid.Pile([
            urwid.Text(("header", "  ARCH LINUX INSTALLER  ·  GUIDED SETUP")),
            urwid.Text(("header_sub", "  A clean, profile-driven installation experience")),
        ])
        self.workspace = urwid.WidgetPlaceholder(self._build_page())
        self.help = urwid.Pile([
            urwid.Text(("muted", "  ↑/↓ Navigate   ←/→ Previous/Next   TAB Focus   SPACE Toggle   ENTER Select")),
            urwid.Text(("muted", "  F6/F7 Steps   F5 Refresh hardware   ESC Back   F10 Exit")),
        ])
        self.frame = urwid.Frame(
            body=self.workspace,
            header=urwid.Pile([self.header, urwid.Divider("─")]),
            footer=urwid.Pile([urwid.Divider("─"), self.help]),
        )
        self.loop = urwid.MainLoop(self.frame, palette=PALETTE, unhandled_input=self._unhandled, handle_mouse=False)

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
        self.loop.run()

    def _capture(self):
        for key in ("hostname", "username", "password", "password_confirm", "luks", "luks_confirm"):
            widget = self.widgets.get(key)
            if isinstance(widget, urwid.Edit):
                self.form[key] = widget.edit_text
        for key in ("filesystem", "btrfs", "aur", "yay", "no_aur"):
            widget = self.widgets.get(key)
            if isinstance(widget, urwid.RadioButton) and widget.state:
                self.form["filesystem"] = "btrfs" if key == "btrfs" else "ext4" if key == "filesystem" else self.form.get("filesystem", "ext4")
                if key in ("aur", "yay", "no_aur"):
                    self.form["aur"] = {"aur": "paru", "yay": "yay", "no_aur": "none"}[key]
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

    def _build_page(self):
        """Build one box-sized wizard page; its ListBox owns vertical scrolling."""
        self.widgets = {}
        self.component_widgets = {}
        index = [item[0] for item in PAGES].index(self.page) + 1
        title = next(label for key, label, _ in PAGES if key == self.page)
        heading = urwid.Pile([
            urwid.Text(("accent", f"  STEP {index:02d} OF {len(PAGES):02d}   /   {title.upper()}")),
            urwid.Text(("muted", f"  {DESCRIPTIONS[self.page]}")),
            urwid.Divider("─"),
        ])
        step_labels = []
        for number, (key, label, _) in enumerate(PAGES, 1):
            if key == self.page:
                step_labels.append(("step_active", f"  ● {number}. {label}  "))
            elif number < index:
                step_labels.append(("step_done", f"  ✓ {number}  "))
            else:
                step_labels.append(("step_pending", f"  ○ {number}  "))
        step_line = urwid.Text(step_labels)
        return urwid.Frame(
            body=urwid.Padding(self._page_content(), left=2, right=2),
            header=heading,
            footer=urwid.Pile([urwid.Divider("─"), step_line]),
        )

    def _page_content(self):
        return {
            "overview": self._overview, "profile": self._profile, "storage": self._storage,
            "system": self._system, "components": self._components, "summary": self._summary,
        }[self.page]()

    def _overview(self):
        rows = [
            section("Detected hardware"),
            urwid.Text([("muted", "CPU       "), ("component", self.hw.get("cpu", "Unknown")), f"  ({self.hw.get('cpu_vendor', 'Unknown')})"]),
            urwid.Text([("muted", "Memory    "), ("component", f"{self.hw.get('memory_kib', 0) // 1024} MiB")]),
            urwid.Text([("muted", "GPU       "), ", ".join(self.hw.get("gpus", [])) or "Not detected"]),
            urwid.Text([("muted", "Network   "), ", ".join(self.hw.get("network", [])) or "Not detected"]),
            urwid.Text([("muted", "Platform  "), f"UEFI {'Yes' if self.hw.get('uefi') else 'No'}  ·  Laptop {'Yes' if self.hw.get('laptop') else 'No'}  ·  VM {'Yes' if self.hw.get('virtual_machine') else 'No'}"]),
            urwid.Divider(),
            section("Storage devices"),
        ]
        for disk in self.hw.get("disks", []):
            rows.append(urwid.Text([("component", f"  {disk['path']}"), ("muted", f"  {disk.get('model') or 'Unknown'}  ·  {disk.get('size', 0)/1024**3:.1f} GiB")]))
        if not self.hw.get("disks"):
            rows.append(muted("No physical disks detected."))
        rows += [urwid.Divider(), section("Recommended profile"), urwid.Text(("success", f"  ✓  {self.profile}"))]
        return urwid.ListBox(urwid.SimpleFocusListWalker(rows))

    def _profile(self):
        group = []
        buttons = [urwid.RadioButton(group, p, state=p == self.profile, on_state_change=self._profile_changed, user_data=p) for p in PROFILES]
        self.widgets["profile"] = buttons
        return urwid.ListBox(urwid.SimpleFocusListWalker([
            section("Select installation profile"),
            muted("The selected profile determines the default software and hardware configuration."),
            urwid.Divider(),
            *[control(button) for button in buttons],
        ]))

    def _profile_changed(self, button, state, profile):
        if state:
            self._capture()
            self.profile = profile
            defaults = set(default_components(profile, self.catalog))
            self.component_values = {item["id"]: item["id"] in defaults for item in self.catalog["components"]}
            self._refresh()

    def _storage(self):
        rows = [
            section("Available disks"),
            muted("Select a disk, then assign its purpose with the keyboard shortcuts below."),
            urwid.Divider(),
        ]
        self.disk_rows = list(self.hw.get("disks", []))
        for i, disk in enumerate(self.disk_rows):
            selection = next((x for x in self.disk_choices if x.device == disk["path"]), None)
            role = selection.role.upper() if selection else "UNASSIGNED"
            label = f"{role:10} {disk['path']:12} {(disk.get('model') or 'Unknown')[:20]:20} {disk.get('size',0)/1024**3:7.1f} GiB"
            button = urwid.Button(("selected" if i == self.disk_index else "button", label), self._select_disk, i)
            rows.append(urwid.AttrMap(button, "button", "button_focus"))
        if not self.disk_rows:
            rows.append(muted("No disks detected."))
        rows += [
            urwid.Divider(),
            section("Disk role actions"),
            urwid.Text([("step_active", "  S  SYSTEM"), ("muted", "     "), ("step_active", "H  HOME"), ("muted", "     "), ("step_active", "D  DATA"), ("muted", "     "), ("danger", "X  CLEAR")]),
            urwid.Divider(),
            section("LUKS2 encryption"),
        ]
        self.widgets["encryption"] = urwid.CheckBox("Encrypt root and separate /home using LUKS2", state=self._encrypt)
        rows += [control(self.widgets["encryption"]), muted("Encrypt the system disk and the separate /home disk, if selected."), urwid.Text("Passphrase (minimum 8 characters):")]
        self.widgets["luks"] = urwid.Edit("  ", edit_text=self.form["luks"], mask="*")
        self.widgets["luks_confirm"] = urwid.Edit("  ", edit_text=self.form["luks_confirm"], mask="*")
        rows += [control(self.widgets["luks"]), urwid.Text("Confirm passphrase:"), control(self.widgets["luks_confirm"]), muted("Passphrases remain in memory and are never saved or logged.")]
        return urwid.ListBox(urwid.SimpleFocusListWalker(rows))

    def _select_disk(self, button, index):
        self.disk_index = index
        self._refresh()

    def _assign_disk(self, role):
        if not self.disk_rows:
            self._notice("No disk is available.")
            return
        disk = self.disk_rows[self.disk_index]
        existing = next((x for x in self.disk_choices if x.device == disk["path"]), None)
        if role in ("system", "home"):
            conflict = next((x for x in self.disk_choices if x.role == role and x.device != disk["path"]), None)
            if conflict:
                self._notice(f"{role.upper()} role already assigned to {conflict.device}.")
                return
        if existing:
            self.disk_choices.remove(existing)
        if role:
            name = None
            if role == "data":
                used = {x.data_name for x in self.disk_choices if x.role == "data"}
                n = 1
                while f"data{n}" in used:
                    n += 1
                name = f"data{n}"
            self.disk_choices.append(DiskSelection(disk["path"], disk["stable_id"], role, name))
        self._refresh()

    def _system(self):
        rows = [section("System identity"), urwid.Text("Hostname:")]
        self.widgets["hostname"] = urwid.Edit("  ", edit_text=self.form["hostname"])
        self.widgets["username"] = urwid.Edit("  ", edit_text=self.form["username"])
        rows += [control(self.widgets["hostname"]), urwid.Text("Username:"), control(self.widgets["username"]), urwid.Divider(), section("Filesystem")]
        filesystem_group = []
        self.widgets["filesystem"] = urwid.RadioButton(filesystem_group, "ext4", state=self.form["filesystem"] == "ext4")
        self.widgets["btrfs"] = urwid.RadioButton(filesystem_group, "btrfs", state=self.form["filesystem"] == "btrfs")
        rows += [control(self.widgets["filesystem"]), control(self.widgets["btrfs"]), muted("Kernel: linux-zen (fixed)"), urwid.Divider(), section("AUR helper")]
        aur_group = []
        self.widgets["aur"] = urwid.RadioButton(aur_group, "paru", state=self.form["aur"] == "paru")
        self.widgets["yay"] = urwid.RadioButton(aur_group, "yay", state=self.form["aur"] == "yay")
        self.widgets["no_aur"] = urwid.RadioButton(aur_group, "Disabled", state=self.form["aur"] == "none")
        rows += [control(self.widgets["aur"]), control(self.widgets["yay"]), control(self.widgets["no_aur"]), urwid.Divider(), section("User password (required)")]
        self.widgets["password"] = urwid.Edit("  ", edit_text=self.form["password"], mask="*")
        self.widgets["password_confirm"] = urwid.Edit("  ", edit_text=self.form["password_confirm"], mask="*")
        rows += [urwid.Text("Password:"), control(self.widgets["password"]), urwid.Text("Confirm password:"), control(self.widgets["password_confirm"]), muted("Timezone: Europe/Kyiv  ·  Locales: en_US.UTF-8 + uk_UA.UTF-8  ·  Keyboard: us + ua")]
        return urwid.ListBox(urwid.SimpleFocusListWalker(rows))

    def _components(self):
        rows = [section("Optional software"), muted("Use SPACE to toggle a component. Profile defaults are preselected."), urwid.Divider()]
        categories = list(dict.fromkeys(self.catalog.get("categories", []) + [x.get("category", "Other") for x in self.catalog["components"]]))
        for category in categories:
            rows.append(section(category))
            if category == "Virtualization":
                self.widgets["vm_enabled"] = urwid.CheckBox("Enable virtualization tools", state=self.vm_enabled)
                rows.append(control(self.widgets["vm_enabled"]))
                group = []
                for key, label in (("vm-boxes", "GNOME Boxes (recommended)"), ("vm-manager", "Virtual Machine Manager"), ("vm-cockpit", "Cockpit Machines")):
                    name = {"vm-boxes":"vm_frontend","vm-manager":"vm_manager","vm-cockpit":"vm_cockpit"}[key]
                    self.widgets[name] = urwid.RadioButton(group, label, state=self.vm_frontend == key, user_data=key)
                    rows.append(control(self.widgets[name]))
                continue
            for item in self.catalog["components"]:
                if item.get("category", "Other") != category:
                    continue
                cid = item["id"]
                check = urwid.CheckBox(
                    [("component", item["name"]), ("muted", f"  —  {item.get('description', cid)}")],
                    state=self.component_values.get(cid, False),
                )
                self.component_widgets[cid] = check
                rows.append(control(check))
        return urwid.ListBox(urwid.SimpleFocusListWalker(rows))

    def _selected_components(self):
        self._capture()
        selected = [cid for cid, value in self.component_values.items() if value]
        if self.vm_enabled:
            selected.append(self.vm_frontend)
        return list(dict.fromkeys(selected))

    def _summary_text(self):
        components = self._selected_components()
        packages, errors = resolve_packages(components, self.catalog)
        disks = [f"{d.role.upper()}: {d.device} [{d.stable_id}]" for d in self.disk_choices] or ["No disks selected"]
        lines = [f"Profile: {self.profile}", "Kernel: linux-zen",
                 f"Filesystem: {self.form['filesystem']}", f"Encryption: {'LUKS2' if self._encrypt else 'Disabled'}",
                 "Selected disks:", *[f"  {x}" for x in disks],
                 f"Optional components: {len(components)}", f"Resolved packages: {len(packages)}"]
        if errors:
            lines += ["Package selection errors:", *errors]
        return "\n".join(lines)

    def _summary(self):
        _, errors = resolve_packages(self._selected_components(), self.catalog)
        rows = [
            section("Installation summary"),
            muted("Review these settings carefully before starting the installation."),
            urwid.Divider(),
            urwid.Text(self._summary_text()),
            urwid.Divider(),
            urwid.AttrMap(
                urwid.Text("  ⚠  ALL DATA ON SELECTED DISKS WILL BE PERMANENTLY DESTROYED."),
                "danger",
            ),
            urwid.Divider(),
        ]
        self.widgets["save"] = urwid.Button("Save installation plan", self._save_plan)
        self.widgets["install"] = urwid.Button("ERASE SELECTED DISKS AND INSTALL", self._start_install)
        rows += [urwid.AttrMap(self.widgets["save"], "button", "button_focus"), urwid.AttrMap(self.widgets["install"], "danger", "selected_focus")]
        if errors:
            rows.append(urwid.Text("\n".join(errors)))
        return urwid.ListBox(urwid.SimpleFocusListWalker(rows))

    def _build_plan(self):
        self._capture()
        components = self._selected_components()
        packages, errors = resolve_packages(components, self.catalog)
        helper = self.form["aur"] if self.form["aur"] in ("paru", "yay") else None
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
                + ". Choose paru/yay or deselect those components."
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

    def _install_screen(self):
        """Box-sized installation view; the log ListBox expands in the body."""
        self.progress_bar = urwid.ProgressBar("progress_empty", "progress", current=0, done=100)
        self.percent_text = urwid.Text("0%")
        self.status = urwid.Text("Starting pre-installation checks…")
        self.log_walker = urwid.SimpleFocusListWalker([urwid.Text("Installation started.")])
        self.log_box = urwid.ListBox(self.log_walker)
        self.result = urwid.Text("")
        header = urwid.Pile([
            section("INSTALLATION IN PROGRESS"),
            self.status,
            self.progress_bar,
            self.percent_text,
            urwid.Divider(),
            section("INSTALLATION LOG"),
        ])
        return urwid.Frame(
            body=self.log_box,
            header=header,
            footer=self.result,
        )

    def _installation_worker(self, plan):
        class QueueHandler(logging.Handler):
            def emit(inner, record):
                self.messages.put(("log", inner.format(record)))
        handler = QueueHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))
        root_logger = logging.getLogger()
        root_logger.addHandler(handler)
        try:
            targets = [StorageTarget(d.device, d.stable_id, d.role, d.data_name) for d in plan.disks]
            minimum = (20 if plan.profile != "Minimal/CLI" else 8) * 1024**3
            self.messages.put(("progress", (5, "Checking selected disks, active swap and mount status…")))
            blockers = preflight(targets, min_system_bytes=minimum)
            if blockers:
                raise RuntimeError("Storage checks failed: " + "; ".join(blockers))
            self.messages.put(("progress", (15, "Checking live environment and package repositories…")))
            warnings = prepare_live_environment(plan, self.hw)
            self.messages.put(("progress", (25, "Preparing selected disks…")))
            partition_and_mount(targets, filesystem=plan.filesystem, confirmed=True,
                                min_system_bytes=minimum, encryption_enabled=plan.encryption_enabled,
                                luks_passphrase=self.luks_passphrase or None)
            self.messages.put(("progress", (35, "Installing base system and selected packages…")))
            warnings += install_target(plan, self.hw, user_password=self.user_password,
                progress_callback=lambda percent, message: self.messages.put(("progress", (percent, message))))
            self.messages.put(("done", (True, list(dict.fromkeys(warnings)))))
        except Exception as exc:
            logging.exception("Installation failed")
            self.messages.put(("done", (False, str(exc))))
        finally:
            root_logger.removeHandler(handler)
            self.user_password = ""
            self.luks_passphrase = ""

    def _poll_messages(self, loop, user_data):
        while True:
            try:
                kind, payload = self.messages.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                value, message = payload
                self.progress_bar.set_completion(max(0, min(100, int(value))))
                self.percent_text.set_text(f"{int(value):3d}%")
                self.status.set_text(str(message))
            elif kind == "log":
                self._append_log(str(payload))
            elif kind == "done":
                self.install_active = False
                self.install_done = True
                success, detail = payload
                if success:
                    self.progress_bar.set_completion(100)
                    self.percent_text.set_text("100%")
                    self.status.set_text("Installation completed successfully.")
                    message = "Remove the ISO and reboot."
                    if detail:
                        message += "\nWarnings: " + "; ".join(detail)
                else:
                    message = "INSTALLATION FAILED\n" + str(detail)
                    self.status.set_text("Installation failed.")
                self.result.set_text(message)
                self._append_log(message)
        if self.install_active:
            self.loop.set_alarm_in(0.2, self._poll_messages)

    def _append_log(self, line):
        self.log_walker.append(urwid.Text(line))
        if len(self.log_walker) > 500:
            del self.log_walker[0]
        self.log_box.set_focus(len(self.log_walker) - 1)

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
        self.workspace.original_widget = self._build_page()
        self.loop.draw_screen()

    def _change_page(self, delta):
        keys = [x[0] for x in PAGES]
        self._capture()
        self.page = keys[(keys.index(self.page) + delta) % len(keys)]
        self._refresh()

    def _unhandled(self, key):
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
        elif self.page == "storage" and key in ("s", "h", "d", "x"):
            self._assign_disk({"s": "system", "h": "home", "d": "data", "x": None}[key])
