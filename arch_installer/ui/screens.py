"""Urwid wizard page construction and selection behavior."""
from __future__ import annotations

import urwid

from ..models import DiskSelection, PROFILES
from ..planner import default_components, resolve_packages
from .navigation import PAGES, DESCRIPTIONS
from .theme import PALETTE, section, muted


class ScreenMixin:
    def _build_root(self):
        self.header = urwid.Text(("header", "  ARCH LINUX INSTALLER                                      Guided setup"))
        self.workspace = urwid.WidgetPlaceholder(self._build_page())
        self.help = urwid.Text(("muted", " ↑↓ Navigate   ←→ Pages   TAB Focus   F6/F7 Steps   SPACE Toggle   ENTER Select   ESC Back   F10 Exit"))
        self.frame = urwid.Frame(
            body=self.workspace,
            header=urwid.AttrMap(self.header, "header"),
            footer=urwid.Pile([urwid.Divider("─"), self.help]),
        )
        self.loop = urwid.MainLoop(self.frame, palette=PALETTE, unhandled_input=self._unhandled, handle_mouse=False)

    def _build_page(self):
        """Build one box-sized wizard page; its ListBox owns vertical scrolling."""
        self.widgets = {}
        self.component_widgets = {}
        index = [item[0] for item in PAGES].index(self.page) + 1
        title = next(label for key, label, _ in PAGES if key == self.page)
        heading = urwid.Pile([
            urwid.Text(("accent", f"STEP {index:02d} / {len(PAGES):02d}   {title.upper()}")),
            urwid.Text(("muted", DESCRIPTIONS[self.page])),
            urwid.Divider("─"),
        ])
        return urwid.Frame(body=self._page_content(), header=heading)

    def _page_content(self):
        return {
            "overview": self._overview, "profile": self._profile, "storage": self._storage,
            "system": self._system, "components": self._components, "summary": self._summary,
        }[self.page]()

    def _overview(self):
        gpu_names = [line.split(": ", 1)[-1].split(" [", 1)[0] for line in self.hw.get("gpus", [])]
        interfaces = []
        for line in self.hw.get("network", []):
            fields = line.split()
            if not fields or fields[0] == "lo":
                continue
            name = fields[0]
            kind = "Wi-Fi" if name.startswith(("wl", "wlan")) else "Mobile broadband" if name.startswith(("ww", "ppp")) else "Ethernet"
            interfaces.append(f"{kind}: detected")
        platform_name = "Laptop" if self.hw.get("laptop") else "Virtual machine" if self.hw.get("virtual_machine") else "Desktop"
        rows = [
            section("SYSTEM"),
            urwid.Text(f"Processor       {self.hw.get('cpu', 'Unknown')}"),
            urwid.Text(f"Graphics        {', '.join(gpu_names) or 'Not detected'}"),
            urwid.Text(f"Memory          {self.hw.get('memory_kib', 0) // 1024**2} GiB"),
            urwid.Text(f"Platform        {platform_name}"),
            urwid.Text(f"Firmware        {'UEFI' if self.hw.get('uefi') else 'Legacy BIOS'}"),
            urwid.Divider(), section("NETWORK"),
        ]
        rows.extend(urwid.Text(value) for value in dict.fromkeys(interfaces))
        if not interfaces: rows.append(muted("No network interfaces detected."))
        rows += [urwid.Divider(), section("STORAGE")]
        for disk in self.hw.get("disks", []):
            kind = "Removable USB" if disk.get("removable") else (disk.get("transport") or "Internal").upper()
            rows.append(urwid.Text(f"{disk.get('model') or disk['path']}  ·  {disk.get('size', 0)/1024**3:.1f} GiB  ·  {kind}"))
        if not self.hw.get("disks"): rows.append(muted("No storage devices detected."))
        rows += [urwid.Divider(), section("RECOMMENDED PROFILE"), urwid.Text(self.profile),
                 muted("You can review or change this recommendation in the next step.")]
        return urwid.ListBox(urwid.SimpleFocusListWalker(rows))

    def _profile(self):
        group = []
        labels = {
            "AMD Desktop": "AMD System", "Intel Desktop": "Intel System",
            "AMD_CPU-NVIDIA_GPU": "AMD System with NVIDIA Graphics",
            "Intel_CPU-NVIDIA_GPU": "Intel System with NVIDIA Graphics",
            "Laptop": "Laptop", "VM": "Virtual Machine",
            "Minimal/CLI": "Minimal Installation (CLI)",
        }
        buttons = [urwid.RadioButton(group, labels[p], state=p == self.profile,
                    on_state_change=self._profile_changed, user_data=p) for p in PROFILES]
        self.widgets["profile"] = buttons
        return urwid.ListBox(urwid.SimpleFocusListWalker([
            section("SELECT INSTALLATION PROFILE"),
            urwid.Text("Recommended profile is selected automatically. You can change it at any time."),
            urwid.Divider(), *buttons
        ]))

    def _profile_changed(self, button, state, profile):
        if state:
            self._capture()
            self.profile = profile
            defaults = set(default_components(profile, self.catalog))
            self.component_values = {item["id"]: item["id"] in defaults for item in self.catalog["components"]}
            self._refresh()

    def _storage(self):
        self.disk_rows = [disk for disk in self.hw.get("disks", []) if not disk.get("removable")]
        system_path = next((item.device for item in self.disk_choices if item.role == "system"), None)
        home_path = next((item.device for item in self.disk_choices if item.role == "home"), None)
        rows = [
            section("SYSTEM DISK"),
            urwid.Text("Choose the disk for the operating system. Its partition table will be recreated."),
            urwid.Divider(),
        ]
        system_group = []
        for disk in self.disk_rows:
            label = f"{disk.get('model') or 'Internal drive'}  ·  {disk.get('size', 0)/1024**3:.1f} GB  ·  {disk['path']}"
            rows.append(urwid.RadioButton(
                system_group, label, state=disk["path"] == system_path,
                on_state_change=self._system_disk_changed, user_data=disk,
            ))

        available_home_disks = [
            disk for disk in self.disk_rows
            if system_path and disk["path"] != system_path
        ]
        if len(self.disk_rows) > 1 and system_path and available_home_disks:
            rows += [
                urwid.Divider(), section("OPTIONAL SEPARATE /HOME"),
                urwid.Text("Select another internal disk to create and format a dedicated /home filesystem."),
            ]
            home_group = []
            rows.append(urwid.RadioButton(
                home_group, "Keep /home on the system disk",
                state=home_path is None, on_state_change=self._home_disk_changed,
                user_data=None,
            ))
            for disk in available_home_disks:
                label = f"{disk.get('model') or 'Internal drive'}  ·  {disk.get('size', 0)/1024**3:.1f} GB  ·  {disk['path']}"
                rows.append(urwid.RadioButton(
                    home_group, label, state=disk["path"] == home_path,
                    on_state_change=self._home_disk_changed, user_data=disk,
                ))
            rows.append(muted("The selected /home disk will be fully repartitioned and formatted. Existing data will be lost."))

        removable = [disk for disk in self.hw.get("disks", []) if disk.get("removable")]
        if removable:
            rows += [urwid.Divider(), section("REMOVABLE MEDIA")]
            rows.extend(muted(f"{disk.get('model') or 'USB drive'} · {disk.get('size', 0)/1024**3:.1f} GB · Not selectable")
                        for disk in removable)
        if not self.disk_rows:
            rows.append(muted("No suitable internal drives detected."))
        rows += [urwid.Divider(), section("DISK ENCRYPTION")]
        self.widgets["encryption"] = urwid.CheckBox(
            "Encrypt the system and separate /home disks using LUKS2", state=self._encrypt
        )
        rows += [self.widgets["encryption"], urwid.Text("Passphrase (minimum 8 characters):")]
        self.widgets["luks"] = urwid.Edit("  ", edit_text=self.form["luks"], mask="*")
        self.widgets["luks_confirm"] = urwid.Edit("  ", edit_text=self.form["luks_confirm"], mask="*")
        rows += [self.widgets["luks"], urwid.Text("Confirm passphrase:"), self.widgets["luks_confirm"],
                 muted("Passphrases remain in memory and are never saved or logged.")]
        return urwid.ListBox(urwid.SimpleFocusListWalker(rows))

    def _system_disk_changed(self, button, state, disk):
        if state:
            home = next((item for item in self.disk_choices if item.role == "home"), None)
            self.disk_choices = [DiskSelection(disk["path"], disk["stable_id"], "system")]
            if home and home.device != disk["path"]:
                self.disk_choices.append(home)
            self._refresh()

    def _home_disk_changed(self, button, state, disk=None):
        if not state:
            return
        system = next((item for item in self.disk_choices if item.role == "system"), None)
        selections = [system] if system else []
        if disk is not None and system and disk["path"] != system.device:
            selections.append(DiskSelection(disk["path"], disk["stable_id"], "home"))
        self.disk_choices = selections

    def _system(self):
        rows = [section("SYSTEM IDENTITY"), urwid.Text("Hostname:")]
        self.widgets["hostname"] = urwid.Edit("  ", edit_text=self.form["hostname"])
        self.widgets["username"] = urwid.Edit("  ", edit_text=self.form["username"])
        rows += [self.widgets["hostname"], urwid.Text("Username:"), self.widgets["username"], urwid.Divider(), section("FILESYSTEM")]
        filesystem_group = []
        self.widgets["filesystem"] = urwid.RadioButton(filesystem_group, "ext4", state=self.form["filesystem"] == "ext4")
        self.widgets["btrfs"] = urwid.RadioButton(filesystem_group, "btrfs", state=self.form["filesystem"] == "btrfs")
        rows += [self.widgets["filesystem"], self.widgets["btrfs"], urwid.Text("Kernel: linux-zen (fixed)"), urwid.Divider(), section("AUR SUPPORT")]
        aur_group = []
        self.widgets["yay"] = urwid.RadioButton(aur_group, "yay", state=self.form["aur"] == "yay")
        self.widgets["no_aur"] = urwid.RadioButton(aur_group, "Disabled", state=self.form["aur"] == "none")
        rows += [self.widgets["yay"], self.widgets["no_aur"], urwid.Divider(), section("USER PASSWORD (REQUIRED)")]
        self.widgets["password"] = urwid.Edit("  ", edit_text=self.form["password"], mask="*")
        self.widgets["password_confirm"] = urwid.Edit("  ", edit_text=self.form["password_confirm"], mask="*")
        rows += [urwid.Text("Password:"), self.widgets["password"], urwid.Text("Confirm password:"), self.widgets["password_confirm"], muted("Europe/Kyiv · en_US.UTF-8 + uk_UA.UTF-8 · us + ua")]
        return urwid.ListBox(urwid.SimpleFocusListWalker(rows))

    def _components(self):
        rows = [section("OPTIONAL SOFTWARE"), urwid.Text("All components are selected by default. Uncheck anything you do not need."), urwid.Divider()]
        categories = list(dict.fromkeys(self.catalog.get("categories", []) + [x.get("category", "Other") for x in self.catalog["components"]]))
        for category in categories:
            rows.append(section(category))
            if category == "Virtualization":
                self.widgets["vm_enabled"] = urwid.CheckBox(
                    "Enable virtualization tools",
                    state=self.vm_enabled,
                    on_state_change=self._vm_enabled_changed,
                )
                rows.append(self.widgets["vm_enabled"])
                self.vm_options = urwid.WidgetPlaceholder(self._vm_options_widget())
                rows.append(self.vm_options)
                continue
            for item in self.catalog["components"]:
                if item.get("category", "Other") != category:
                    continue
                cid = item["id"]
                check = urwid.CheckBox(f"{item['name']} — {item.get('description', cid)}", state=self.component_values.get(cid, False))
                self.component_widgets[cid] = check
                rows.append(check)
        return urwid.ListBox(urwid.SimpleFocusListWalker(rows))

    def _vm_options_widget(self):
        if not self.vm_enabled:
            for key in ("vm_frontend", "vm_manager", "vm_cockpit"):
                self.widgets.pop(key, None)
            return urwid.Text("")

        if self.vm_frontend not in {"vm-boxes", "vm-manager", "vm-cockpit"}:
            self.vm_frontend = "vm-boxes"

        group = []
        options = []
        for key, label, name in (
            ("vm-boxes", "GNOME Boxes", "vm_frontend"),
            ("vm-manager", "Virtual Machine Manager", "vm_manager"),
            ("vm-cockpit", "Cockpit Machines", "vm_cockpit"),
        ):
            button = urwid.RadioButton(
                group,
                label,
                state=self.vm_frontend == key,
                on_state_change=self._vm_frontend_changed,
                user_data=key,
            )
            self.widgets[name] = button
            options.append(button)
        return urwid.Padding(urwid.Pile(options), left=4)

    def _vm_enabled_changed(self, checkbox, state):
        self.vm_enabled = state
        self.vm_options.original_widget = self._vm_options_widget()
        self.loop.draw_screen()

    def _vm_frontend_changed(self, button, state, frontend):
        if state:
            self.vm_frontend = frontend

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
        rows = [section("INSTALLATION SUMMARY"), urwid.Text(self._summary_text()), urwid.Divider(),
                urwid.AttrMap(urwid.Text("WARNING: ALL DATA ON SELECTED DISKS WILL BE PERMANENTLY DESTROYED."), "danger"),
                urwid.Divider()]
        self.widgets["save"] = urwid.Button("Save installation plan", self._save_plan)
        self.widgets["install"] = urwid.Button("ERASE SELECTED DISKS AND INSTALL", self._start_install)
        rows += [self.widgets["save"], urwid.AttrMap(self.widgets["install"], "danger", "selected_focus")]
        if errors:
            rows.append(urwid.Text("\n".join(errors)))
        return urwid.ListBox(urwid.SimpleFocusListWalker(rows))
